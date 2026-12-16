"""사내 LLM 연동 시험 (TODO 471) — 가짜 OpenAI 호환 서버로 설정 · 키 · 보내기 · 오류 · 권한을 본다."""
from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("MD_MGMT_VAULT", str(tmp_path / "vault"))
    monkeypatch.setenv("MD_MGMT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MD_MGMT_SHARE", "1")
    get_settings.cache_clear()
    from app import share, who
    from app.services import llm

    monkeypatch.setattr(share, "_today", {"date": None, "ips": set(), "requests": 0})
    monkeypatch.setattr(share, "_seen", {})
    who.forget()
    seen: list[httpx.Request] = []
    state = {"status": 200, "text": "invalid api key", "models": ["qwen2.5-32b", "qwen2.5-7b"], "deny_chat": False}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if state["status"] != 200:
            return httpx.Response(state["status"], text=state["text"])
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": name} for name in state["models"]]})
        if state["deny_chat"]:
            return httpx.Response(403, json={"error": {"message": "key not allowed to access model", "type": "key_model_access_denied"}})
        body = json.loads(request.content)
        return httpx.Response(200, json={
            "model": body.get("model", "x"),
            "choices": [{"message": {"role": "assistant", "content": f"답: {body['messages'][-1]['content']}"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}})

    monkeypatch.setattr(llm, "_client", lambda data: httpx.Client(transport=httpx.MockTransport(handler)))
    from app.main import app

    with TestClient(app, client=("127.0.0.1", 51101)) as owner, \
            TestClient(app, client=("10.0.0.7", 51102)) as leader, \
            TestClient(app, client=("10.0.0.5", 51103)) as member, \
            TestClient(app, client=("10.0.0.9", 51104)) as viewer:
        assert owner.put("/api/people", json={"people": [
            {"name": "팀장님", "leader": True, "ips": ["10.0.0.7"]}, {"name": "가팀원", "ips": ["10.0.0.5"]}]}).status_code == 200
        yield {"owner": owner, "leader": leader, "member": member, "viewer": viewer, "seen": seen, "state": state,
               "home": tmp_path / "home", "vault": tmp_path / "vault"}
    who.forget()
    get_settings.cache_clear()


def test_settings_key_never_returned_and_kept_outside_vault(env):
    owner = env["owner"]
    first = owner.get("/api/llm").json()
    assert first["enabled"] is False and first["has_key"] is False
    saved = owner.put("/api/llm", json={"url": "http://10.0.0.50:8000/", "model": "qwen2.5-32b", "api_key": "sk-secret-123456"}).json()
    assert saved["has_key"] is True and saved["key_hint"] == "…3456" and "sk-secret" not in json.dumps(saved)
    assert saved["endpoint"] == "http://10.0.0.50:8000/v1/chat/completions"
    # 키는 데이터 폴더(백업 대상) 밖 — 프로그램 폴더의 llm-config.json
    assert (env["home"] / "llm-config.json").is_file()
    assert "sk-secret" not in "".join(p.read_text(encoding="utf-8", errors="ignore") for p in env["vault"].rglob("*") if p.is_file())
    # 키를 비운 채 저장하면 그대로 · clear_key 로만 지운다
    assert owner.put("/api/llm", json={"model": "qwen2.5-7b"}).json()["has_key"] is True
    assert owner.put("/api/llm", json={"clear_key": True}).json()["has_key"] is False
    assert owner.put("/api/llm", json={"url": "10.0.0.50:8000"}).status_code == 400   # http:// 없음


def test_url_shapes():
    from app.services import llm

    for url in ("http://h:8000", "http://h:8000/v1", "http://h:8000/v1/", "http://h:8000/v1/chat/completions"):
        assert llm.chat_url(url.rstrip("/")) == "http://h:8000/v1/chat/completions"
        assert llm.models_url(url.rstrip("/")) == "http://h:8000/v1/models"


def test_chat_and_models(env):
    owner, seen = env["owner"], env["seen"]
    owner.put("/api/llm", json={"url": "http://10.0.0.50:8000/v1", "model": "qwen2.5-32b", "api_key": "sk-secret-123456"})
    # 꺼져 있으면 보내지 않는다
    off = owner.post("/api/llm/chat", json={"prompt": "안녕"})
    assert off.status_code == 409 and not seen
    owner.put("/api/llm", json={"enabled": True})
    models = owner.post("/api/llm/models").json()
    assert models["models"] == ["qwen2.5-32b", "qwen2.5-7b"]
    result = owner.post("/api/llm/chat", json={"prompt": "주간 이슈 요약", "system": "한국어로", "temperature": 0.2, "max_tokens": 100}).json()
    assert result["text"] == "답: 주간 이슈 요약" and result["usage"]["total_tokens"] == 8 and result["finish_reason"] == "stop"
    request = seen[-1]
    assert str(request.url) == "http://10.0.0.50:8000/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer sk-secret-123456"
    body = json.loads(request.content)
    assert body["model"] == "qwen2.5-32b" and body["messages"][0] == {"role": "system", "content": "한국어로"} and body["max_tokens"] == 100
    assert owner.post("/api/llm/chat", json={"prompt": "  "}).status_code == 400


def test_errors_are_explained(env):
    owner = env["owner"]
    owner.put("/api/llm", json={"url": "http://10.0.0.50:8000", "enabled": True, "api_key": "sk-wrong-000000"})
    env["state"]["status"] = 401
    bad = owner.post("/api/llm/chat", json={"prompt": "x"})
    assert bad.status_code == 502 and "API 키" in bad.json()["detail"]
    env["state"]["status"] = 404
    assert "404" in owner.post("/api/llm/models").json()["detail"]


def test_only_server_pc(env):
    env["owner"].put("/api/llm", json={"url": "http://10.0.0.50:8000", "api_key": "sk-secret-123456"})
    for who in ("leader", "member", "viewer"):
        client = env[who]
        assert client.get("/api/llm").status_code == 403, who
        assert client.put("/api/llm", json={"enabled": True}).status_code == 403, who
        assert client.post("/api/llm/chat", json={"prompt": "x"}).status_code == 403, who


def test_model_denied_and_single_model_fallback(env):
    """472 — 모델 권한 오류는 사람 말로(보낸 모델 이름과 함께) · 모델 칸이 비었고 서버 모델이 하나면 그것으로."""
    owner, state, seen = env["owner"], env["state"], env["seen"]
    owner.put("/api/llm", json={"url": "http://10.0.0.50:8000/v1", "enabled": True, "api_key": "sk-secret-123456", "model": "qwen-mian"})
    state["deny_chat"] = True
    denied = owner.post("/api/llm/chat", json={"prompt": "x"})
    assert denied.status_code == 502
    detail = denied.json()["detail"]
    assert "'qwen-mian' 모델을 쓸 수 없습니다" in detail and "key_model_access_denied" in detail and "[저장]" in detail
    state["deny_chat"] = False
    # 모델 칸을 비우면 — 서버 모델이 하나뿐일 때 그것으로 보낸다
    owner.put("/api/llm", json={"model": ""})
    state["models"] = ["qwen-main"]
    result = owner.post("/api/llm/chat", json={"prompt": "안녕"}).json()
    assert result["sent_model"] == "qwen-main" and json.loads(seen[-1].content)["model"] == "qwen-main"
    # 둘 이상이면 고르지 않고 모델 없이(서버 기본)
    state["models"] = ["a", "b"]
    result = owner.post("/api/llm/chat", json={"prompt": "안녕"}).json()
    assert result["sent_model"] == "" and "model" not in json.loads(seen[-1].content)
    # 그 밖의 오류에도 보낸 모델을 붙인다
    owner.put("/api/llm", json={"model": "qwen-main"})
    state["status"], state["text"] = 500, "boom"
    assert "보낸 모델: qwen-main" in owner.post("/api/llm/chat", json={"prompt": "x"}).json()["detail"]


def test_connection_check_pings_saved_model(env):
    """472 — [연결 시험]은 목록만이 아니라 저장된 모델로 짧은 시험 호출(1토큰)까지 — 키의 모델 권한을 여기서 잡는다."""
    owner, state, seen = env["owner"], env["state"], env["seen"]
    owner.put("/api/llm", json={"url": "http://10.0.0.50:8000/v1", "api_key": "sk-secret-123456", "model": "qwen2.5-32b"})
    ok = owner.post("/api/llm/models").json()
    assert ok["ping"]["ok"] is True and ok["ping"]["model"] == "qwen2.5-32b" and ok["model_listed"] is True
    ping = json.loads(seen[-1].content)
    assert ping["max_tokens"] == 1 and ping["model"] == "qwen2.5-32b"
    state["deny_chat"] = True
    bad = owner.post("/api/llm/models").json()
    assert bad["ok"] is True and bad["ping"]["ok"] is False and "모델을 쓸 수 없습니다" in bad["ping"]["message"]
    owner.put("/api/llm", json={"model": "qwen-typo"})
    assert owner.post("/api/llm/models").json()["model_listed"] is False


def test_report_ai_summary_through_llm(env):
    """473 — 보고 편집 [AI 요약 프롬프트]의 글을 사내 LLM 에 보내 요약 — 서버 · 팀장 PC 만, 켜져 있을 때만."""
    owner, seen = env["owner"], env["seen"]
    project = owner.post("/api/projects", json={"title": "요약 시험 과제", "owners": ["가팀원"]}).json()["id"]
    owner.post(f"/api/projects/{project}/entries", json={"date": "2026-12-15", "title": "시험 일지", "body": "설비 데이터 수집 완료"})
    report = owner.post(f"/api/projects/{project}/reports/draft", json={"report_date": "2026-12-16"}).json()
    rid = report["id"]
    # 꺼져 있으면 화면은 [복사]만(llm False) · 요약은 409
    assert owner.get(f"/api/reports/{rid}/ai-prompt").json()["llm"] is False
    assert owner.post(f"/api/reports/{rid}/ai-summary", json={"level": "bonbu", "past": 0}).status_code == 409
    owner.put("/api/llm", json={"url": "http://10.0.0.50:8000/v1", "enabled": True, "api_key": "sk-secret-123456", "model": "qwen-main"})
    assert owner.get(f"/api/reports/{rid}/ai-prompt").json()["llm"] is True
    assert env["leader"].get(f"/api/reports/{rid}/ai-prompt").json()["llm"] is True
    done = owner.post(f"/api/reports/{rid}/ai-summary", json={"level": "bonbu", "past": 0}).json()
    sent = json.loads(seen[-1].content)
    prompt = owner.get(f"/api/reports/{rid}/ai-prompt", params={"level": "bonbu", "past": 0}).json()["text"].strip()
    assert sent["messages"][-1]["content"] == prompt and done["text"] == f"답: {prompt}" and done["sent_model"] == "qwen-main"
    # 팀장 PC 도 쓴다 · 팀원 · 읽기 전용은 못 쓴다
    assert env["leader"].post(f"/api/reports/{rid}/ai-summary", json={"level": "sil"}).status_code == 200
    assert env["member"].post(f"/api/reports/{rid}/ai-summary", json={"level": "sil"}).status_code == 403
    assert env["viewer"].post(f"/api/reports/{rid}/ai-summary", json={"level": "sil"}).status_code == 403
    assert owner.post("/api/reports/99999/ai-summary", json={"level": "sil"}).status_code == 404

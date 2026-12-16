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
    state = {"status": 200}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if state["status"] != 200:
            return httpx.Response(state["status"], text="invalid api key")
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen2.5-32b"}, {"id": "qwen2.5-7b"}]})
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

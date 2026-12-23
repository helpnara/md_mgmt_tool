"""사내 LLM 연동 시험 (TODO 471 · 457 의 첫걸음).

설정 › 시험 탭에서 주소 · 모델 · API 키 · 켜기를 적고, 프롬프트를 보내 답을 받아 본다.

* 형식은 **OpenAI 호환**(`POST …/v1/chat/completions`, `GET …/v1/models`) — vLLM · Ollama · LM Studio 등
  사내에 올린 Qwen 대부분이 이 형식이다. 주소는 `http://10.0.0.5:8000` · `…/v1` · `…/v1/chat/completions` 어느 모양으로 적어도 된다.
* 설정은 **데이터 폴더 밖**(프로그램 폴더)의 `llm-config.json` 한 파일에 둔다 — API 키가 백업 ZIP · 내보내기 ·
  되살리기에 섞이지 않게. 업데이트는 이 파일을 건드리지 않는다(updater.PROTECTED).
* 화면에는 키를 돌려주지 않는다(끝 네 글자만). 쓰기 기록 · 오류 기록에 프롬프트 · 답 내용을 남기지 않는다.
* 관리자(서버 PC)만 — 팀장 PC · 팀원 PC 는 이 화면도 끝점도 없다.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

from ..config import program_home

CONFIG_FILE = "llm-config.json"
DEFAULTS: dict[str, Any] = {"enabled": False, "url": "", "model": "", "timeout": 60, "api_key": ""}
MAX_PROMPT = 60_000          # 글자 — 붙여 넣은 메일 · 일지 여러 건도 들어가게
MAX_RAW = 6_000              # 화면에 보일 원문 응답 길이


class LlmError(Exception):
    """화면에 그대로 보일 사람 말 오류."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def config_path() -> Path:
    return program_home() / CONFIG_FILE


def load() -> dict[str, Any]:
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return dict(DEFAULTS)
    out = dict(DEFAULTS)
    if isinstance(data, dict):
        for key, default in DEFAULTS.items():
            value = data.get(key)
            # True · False 는 int 이기도 하다 — 숫자 칸(timeout)에 참거짓이 들어오는 것만 막는다
            if isinstance(value, type(default)) and not (type(default) is int and isinstance(value, bool)):
                out[key] = value
    return out


def _write(data: dict[str, Any]) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # 반쯤 쓴 파일이 남지 않게 — 옆에 쓰고 바꿔 끼운다
    handle, tmp = tempfile.mkstemp(prefix=".llm-", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def public(data: dict[str, Any] | None = None) -> dict[str, Any]:
    """화면에 보낼 것 — 키는 끝 네 글자만."""
    data = data or load()
    key = data.get("api_key") or ""
    return {
        "enabled": bool(data["enabled"]), "url": data["url"], "model": data["model"], "timeout": data["timeout"],
        "has_key": bool(key), "key_hint": f"…{key[-4:]}" if len(key) >= 8 else ("저장됨" if key else ""),
        "endpoint": chat_url(data["url"]) if data["url"] else "",
        "config_file": str(config_path()),
    }


def save(changes: dict[str, Any]) -> dict[str, Any]:
    data = load()
    if "enabled" in changes and changes["enabled"] is not None:
        data["enabled"] = bool(changes["enabled"])
    if changes.get("url") is not None:
        url = str(changes["url"]).strip()
        if url and not url.lower().startswith(("http://", "https://")):
            raise LlmError("주소는 http:// 또는 https:// 로 시작해야 합니다 (예: http://10.0.0.5:8000/v1).", 400)
        data["url"] = url.rstrip("/")
    if changes.get("model") is not None:
        data["model"] = str(changes["model"]).strip()
    if changes.get("timeout") is not None:
        timeout = int(changes["timeout"])
        if not 5 <= timeout <= 600:
            raise LlmError("시간 제한은 5 ~ 600 초 사이로 적어 주세요.", 400)
        data["timeout"] = timeout
    if changes.get("clear_key"):
        data["api_key"] = ""
    elif changes.get("api_key"):
        key = str(changes["api_key"]).strip()
        if any(ch.isspace() for ch in key):
            raise LlmError("API 키에 띄어쓰기 · 줄바꿈이 들어 있습니다 — 키만 붙여 넣어 주세요.", 400)
        data["api_key"] = key
    if data["enabled"] and not data["url"]:
        raise LlmError("연동을 켜려면 LLM 주소를 먼저 적어 주세요.", 400)
    _write(data)
    return public(data)


def _base(url: str) -> str:
    url = url.rstrip("/")
    for tail in ("/chat/completions", "/models"):
        if url.endswith(tail):
            return url[: -len(tail)]
    return url if url.endswith("/v1") else f"{url}/v1"


def chat_url(url: str) -> str:
    return f"{_base(url)}/chat/completions"


def models_url(url: str) -> str:
    return f"{_base(url)}/models"


def _headers(data: dict[str, Any]) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if data.get("api_key"):
        headers["Authorization"] = f"Bearer {data['api_key']}"
    return headers


def _client(data: dict[str, Any]) -> httpx.Client:
    # 사내 LLM 은 사내 주소 — 이 PC 의 프록시 설정을 타지 않게(trust_env=False). 사내 인증서는 그대로 믿지 않는다
    return httpx.Client(timeout=httpx.Timeout(float(data["timeout"]), connect=10.0), trust_env=False)


def _explain(exc: Exception, url: str) -> LlmError:
    if isinstance(exc, httpx.ConnectTimeout):
        return LlmError(f"LLM 서버에 연결하지 못했습니다(10초 안에 답 없음) — 주소 · 포트 · 방화벽을 확인해 주세요: {url}", 504)
    if isinstance(exc, httpx.TimeoutException):
        return LlmError("LLM 이 시간 안에 답하지 않았습니다 — 시간 제한을 늘리거나 프롬프트를 줄여 보세요.", 504)
    if isinstance(exc, httpx.ConnectError):
        return LlmError(f"LLM 서버에 연결하지 못했습니다 — 서버가 켜져 있는지, 주소 · 포트가 맞는지 확인해 주세요: {url}", 502)
    return LlmError(f"LLM 요청이 실패했습니다: {type(exc).__name__}", 502)


# 472 — 모델 권한 오류(LiteLLM 등 앞단 관문): 키는 맞는데 그 키로 이 모델을 쓸 수 없다
_MODEL_DENIED = ("key_model_access_denied", "team_model_access_denied", "model_access_denied", "not allowed to access model",
                 "does not have access to model", "invalid model name")


def _check_status(response: httpx.Response, model: str | None = None) -> None:
    if response.status_code < 400:
        return
    text = response.text[:300].strip()
    sent = f" (보낸 모델: {model or '— 비어 있음'})" if model is not None else ""
    if any(word in text.lower() for word in _MODEL_DENIED):
        raise LlmError(
            f"이 API 키로는 '{model or '(모델 이름 없음)'}' 모델을 쓸 수 없습니다({response.status_code}) — "
            "모델 이름을 [연결 시험]으로 받은 이름과 똑같이 적고 [저장]했는지 확인하고, 맞다면 LLM 담당자에게 이 키의 허용 모델을 확인해 주세요. "
            f"원문: {text}", 502)
    if response.status_code in (401, 403):
        raise LlmError(f"LLM 서버가 거절했습니다({response.status_code}){sent} — API 키 · 키 권한을 확인해 주세요. {text}", 502)
    if response.status_code == 404:
        raise LlmError(f"그 주소에 LLM 끝점이 없습니다(404){sent} — OpenAI 호환 주소(…/v1)인지 확인해 주세요. {text}", 502)
    raise LlmError(f"LLM 서버 오류({response.status_code}){sent}: {text}", 502)


def _json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError as exc:
        raise LlmError(f"LLM 서버의 답이 JSON 이 아닙니다 — OpenAI 호환 주소인지 확인해 주세요. 앞부분: {response.text[:200]}", 502) from exc


def _list_models(data: dict[str, Any]) -> tuple[list[str], str, int]:
    url = models_url(data["url"])
    started = time.perf_counter()
    try:
        with _client(data) as client:
            response = client.get(url, headers=_headers(data))
    except httpx.HTTPError as exc:
        raise _explain(exc, url) from exc
    _check_status(response)
    body = _json(response)
    items = body.get("data") if isinstance(body, dict) else None
    names = [str(item.get("id")) for item in items if isinstance(item, dict) and item.get("id")] if isinstance(items, list) else []
    return names[:50], url, round((time.perf_counter() - started) * 1000)


def _pick_model(data: dict[str, Any], names: list[str] | None = None) -> str:
    """472 — 저장된 모델 이름. 비었고 서버 모델이 하나뿐이면 그것(앞단 관문은 모델 없는 요청을 거절하기도 한다)."""
    if data["model"]:
        return data["model"]
    if names is None:
        try:
            names = _list_models(data)[0]
        except LlmError:
            names = []
    return names[0] if len(names) == 1 else ""


def models() -> dict[str, Any]:
    """연결 시험 — ① 모델 목록(주소 · 형식 · 키로 목록을 볼 수 있는가) ② **저장된 모델로 아주 짧은 시험 호출**
    (472 — 목록은 보이는데 그 키로 모델을 못 쓰는 경우를 여기서 잡는다. 답 1토큰, 내용은 남기지 않는다)."""
    data = load()
    if not data["url"]:
        raise LlmError("LLM 주소를 먼저 적고 저장해 주세요.", 400)
    names, url, elapsed = _list_models(data)
    model = _pick_model(data, names)
    ping: dict[str, Any] = {"model": model}
    started = time.perf_counter()
    try:
        _send(data, model, [{"role": "user", "content": "ping"}], None, 1)
        ping.update(ok=True, message="")
    except LlmError as exc:
        ping.update(ok=False, message=str(exc))
    ping["elapsed_ms"] = round((time.perf_counter() - started) * 1000)
    return {"ok": True, "url": url, "elapsed_ms": elapsed, "models": names, "ping": ping,
            "model_listed": bool(model) and model in names}


def _send(data: dict[str, Any], model: str, messages: list[dict[str, str]], temperature: float | None,
          max_tokens: int | None) -> tuple[dict[str, Any], int, str]:
    payload: dict[str, Any] = {"messages": messages, "stream": False}
    if model:
        payload["model"] = model
    if temperature is not None:
        payload["temperature"] = temperature
    if max_tokens:
        payload["max_tokens"] = max_tokens
    url = chat_url(data["url"])
    started = time.perf_counter()
    try:
        with _client(data) as client:
            response = client.post(url, headers=_headers(data), json=payload)
    except httpx.HTTPError as exc:
        raise _explain(exc, url) from exc
    elapsed = round((time.perf_counter() - started) * 1000)
    _check_status(response, model)
    return _json(response), elapsed, url


def chat(prompt: str, system: str = "", temperature: float | None = None, max_tokens: int | None = None,
         timeout: int | None = None) -> dict[str, Any]:
    """프롬프트 하나를 보내 답을 받는다. 연동이 꺼져 있으면 보내지 않는다."""
    data = load()
    if not data["enabled"]:
        raise LlmError("LLM 연동이 꺼져 있습니다 — [LLM 연동 켜기]를 체크하고 저장한 뒤 보내 주세요.", 409)
    if not data["url"]:
        raise LlmError("LLM 주소를 먼저 적고 저장해 주세요.", 400)
    prompt = (prompt or "").strip()
    if not prompt:
        raise LlmError("보낼 프롬프트를 적어 주세요.", 400)
    if len(prompt) + len(system or "") > MAX_PROMPT:
        raise LlmError(f"프롬프트가 너무 깁니다({len(prompt):,}자) — {MAX_PROMPT:,}자 안으로 줄여 주세요.", 400)
    messages = ([{"role": "system", "content": system.strip()}] if (system or "").strip() else []) + [{"role": "user", "content": prompt}]
    if timeout:                       # 524 — 밤에 미리 정리할 때는 설정보다 오래 기다린다
        data = {**data, "timeout": timeout}
    model = _pick_model(data)
    body, elapsed, url = _send(data, model, messages, temperature, max_tokens)
    try:
        choice = body["choices"][0]
        text = choice["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LlmError("답에 choices[0].message.content 가 없습니다 — OpenAI 호환 형식이 아닌 것 같습니다.", 502) from exc
    raw = json.dumps(body, ensure_ascii=False, indent=2)
    return {
        "text": text if isinstance(text, str) else json.dumps(text, ensure_ascii=False),
        "model": body.get("model") or model, "sent_model": model, "finish_reason": choice.get("finish_reason"),
        "usage": body.get("usage") if isinstance(body.get("usage"), dict) else None,
        "elapsed_ms": elapsed, "url": url,
        "raw": raw[:MAX_RAW] + ("\n…(뒤는 줄임)" if len(raw) > MAX_RAW else ""),
    }

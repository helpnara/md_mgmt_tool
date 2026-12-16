"""사내 LLM 연동 시험 (TODO 471) — 관리자(서버 PC)만. 설명은 services/llm.py."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..services import llm as svc

router = APIRouter(prefix="/api/llm", tags=["llm"])


class LlmSettings(BaseModel):
    enabled: bool | None = None
    url: str | None = Field(default=None, max_length=500)
    model: str | None = Field(default=None, max_length=200)
    timeout: int | None = None
    # 새 키를 적을 때만 보낸다(빈 값이면 그대로). 지우려면 clear_key
    api_key: str | None = Field(default=None, max_length=2000)
    clear_key: bool = False


class ChatIn(BaseModel):
    prompt: str = Field(max_length=svc.MAX_PROMPT)
    system: str = Field(default="", max_length=svc.MAX_PROMPT)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=1, le=32000)


def _run(call):
    try:
        return call()
    except svc.LlmError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@router.get("")
def get_settings() -> dict:
    return svc.public()


@router.put("")
def put_settings(payload: LlmSettings) -> dict:
    return _run(lambda: svc.save(payload.model_dump()))


@router.post("/models")
def test_connection() -> dict:
    return _run(svc.models)


@router.post("/chat")
def chat(payload: ChatIn) -> dict:
    return _run(lambda: svc.chat(payload.prompt, payload.system, payload.temperature, payload.max_tokens))

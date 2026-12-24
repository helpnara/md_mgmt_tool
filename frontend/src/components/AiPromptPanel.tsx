import { useEffect, useState } from "react";
import { api } from "../api";
import { copyAsPlainText } from "../plaintext";
import type { LlmChatResult } from "../types";
import { COPY_FAILED } from "../clipboard";
import { isReadonly } from "../readonly";
import { AI_LEVELS, isAiLevel, type AiLevel } from "../aiLevels";
import { storageGet, storageSet } from "../storage";

const LEVEL_KEY = "md-mgmt:ai-prompt-level";   // 458 — 마지막에 고른 서식(이 PC)
const PAST_KEY = "md-mgmt:ai-prompt-past";     // 462 — 지난 보고 몇 건(이 PC)
const PAST_CHOICES = [0, 1, 3, 5];

/**
 * AI 에게 넘길 글을 **먼저 보여 주고** 복사하게 한다 (TODO 71).
 *
 * 곧바로 클립보드에 넣지 않는 이유는 하나다 — 무엇이 담기는지 모르고 누르게 하면 안 된다.
 * 사내 자료를 다른 도구에 붙여넣는 일이므로, 무엇을 옮기는지는 눈으로 확인하고 결정해야 한다.
 */
export default function AiPromptPanel({ reportId }: { reportId: number }) {
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null); // 불러오기 실패는 그 자리에(351 — 실행 오류가 아니다)
  const [copied, setCopied] = useState(false);
  // 473 — 사내 LLM 연동이 켜져 있으면 [복사] 오른쪽에 [사내 LLM 요약], 답은 프롬프트 아래에
  const [llm, setLlm] = useState(false);
  const [summary, setSummary] = useState<LlmChatResult | null>(null);
  const [summarizing, setSummarizing] = useState(false);
  const [summaryError, setSummaryError] = useState<string | null>(null);
  const [waited, setWaited] = useState(0);
  // 458 — 실 · 본부 · 전사 주요업무 서식. 고르면 그 서식으로 바로 다시 만든다
  const [level, setLevel] = useState<AiLevel>(() => { const kept = storageGet(LEVEL_KEY); return isAiLevel(kept) ? kept : "sil"; });

  // 462 — 이 과제의 지난 확정 보고를 최근 것부터 함께(흐름을 잇고 같은 말을 되풀이하지 않게 · 받은 지시에 답하게)
  const [past, setPast] = useState<number>(() => { const kept = Number(storageGet(PAST_KEY)); return PAST_CHOICES.includes(kept) && storageGet(PAST_KEY) !== null ? kept : 3; });

  useEffect(() => {
    setText(null);
    setError(null);
    setCopied(false);
    setSummary(null);
    setSummaryError(null);
    api
      .aiPrompt(reportId, level, past)
      .then((data) => { setText(data.text); setLlm(Boolean(data.llm)); })
      .catch((err: Error) => setError(err.message));
  }, [reportId, level, past]);

  // 기다리는 동안 몇 초째인지 — LLM 은 수십 초 걸리기도 한다
  useEffect(() => {
    if (!summarizing) return;
    setWaited(0);
    const timer = window.setInterval(() => setWaited((n) => n + 1), 1000);
    return () => window.clearInterval(timer);
  }, [summarizing]);

  async function summarize() {
    setSummarizing(true);
    setSummary(null);
    setSummaryError(null);
    try {
      setSummary(await api.aiSummary(reportId, level, past));
    } catch (err) {
      setSummaryError((err as Error).message);
    } finally {
      setSummarizing(false);
    }
  }

  async function copy() {
    if (!text) return;
    // 공유 주소(비보안 컨텍스트)에서는 폴백으로 넣고, 그래도 안 되면 한국어로 안내한다 (TODO 208)
    if (!(await copyAsPlainText(text))) {
      setError(COPY_FAILED);
      return;
    }
    setError(null);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 3000);
  }

  return (
    <div className="ai-prompt">
      <div className="ai-prompt-head">
        <strong>AI 요약 프롬프트</strong>
        <label className="inline-label ai-prompt-level">
          서식
          <select value={level} data-testid="ai-prompt-level"
            onChange={(event) => { const next = event.target.value as AiLevel; setLevel(next); storageSet(LEVEL_KEY, next); }}>
            {AI_LEVELS.map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}
          </select>
        </label>
        <label className="inline-label ai-prompt-level" title="이 과제의 지난 확정 보고를 최근 것부터 함께 넣습니다 — 흐름을 잇고 같은 말을 되풀이하지 않게">
          지난 보고
          <select value={past} data-testid="ai-prompt-past"
            onChange={(event) => { const next = Number(event.target.value); setPast(next); storageSet(PAST_KEY, String(next)); }}>
            {PAST_CHOICES.map((n) => <option key={n} value={n}>{n === 0 ? "넣지 않음" : `최근 ${n}건`}</option>)}
          </select>
        </label>
        <span className="hint">
          {llm
            ? <>[사내 LLM 요약]으로 바로 요약하거나, 아래 글을 복사해 <b>사내에서 승인된 AI 도구</b>에 붙여넣으세요.</>
            : <>아래 글을 복사해 <b>사내에서 승인된 AI 도구</b>에 붙여넣으세요. 이 도구는 AI 를 부르지 않습니다.</>}
        </span>
        <button className="ghost small" disabled={!text} onClick={() => void copy()}>
          {copied ? "복사했습니다" : "복사"}
        </button>
        {llm && (
          <button className="primary small" disabled={!text || summarizing} data-testid="ai-summary" onClick={() => void summarize()}>
            {summarizing ? `요약 중… ${waited}초` : "사내 LLM 요약"}
          </button>
        )}
      </div>
      {text === null && !error ? (
        <p className="hint">만드는 중…</p>
      ) : (
        <textarea className="ai-prompt-box" value={text ?? ""} readOnly spellCheck={false} />
      )}
      {error && <p className="form-error">{error}</p>}
      {summaryError && <p className="form-error" data-testid="ai-summary-error">{summaryError}</p>}
      {summary && (
        <div className="ai-summary" data-testid="ai-summary-result">
          <p className="hint">
            <b>사내 LLM 답</b> · {summary.sent_model || summary.model} · {(summary.elapsed_ms / 1000).toFixed(1)}초
            {summary.usage?.total_tokens != null && ` · 토큰 ${summary.usage.total_tokens}`} — 고쳐 쓸 곳은 골라 복사해 본문에 붙이세요.
          </p>
          <textarea className="ai-prompt-box ai-summary-box" value={summary.text} readOnly spellCheck={false} data-testid="ai-summary-text" />
        </div>
      )}
      <p className="hint">
        {/* 읽기 전용 공유에서 설정 주소는 막다른 안내 페이지다 — 글자로만 (TODO 208) */}
        과제 상세 정보와 과제 개요도 참고로 함께 들어갑니다. 앞뒤에 붙는 글은 {isReadonly() ? <b>설정 → 서식 → AI 요약 프롬프트</b> : <a href="#/settings?tab=forms">설정 → 서식 → AI 요약 프롬프트</a>}에서
        바꿉니다{isReadonly() && " (서버 PC 에서)"}.
      </p>
    </div>
  );
}

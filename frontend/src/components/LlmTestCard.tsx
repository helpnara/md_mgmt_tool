import { useEffect, useState } from "react";
import Ico from "./Ico";
import { Bot, MessageSquareText, Check, X } from "lucide-react";
import { api } from "../api";
import { copyText } from "../clipboard";
import { notifyError, notifyInfo } from "../notify";
import type { LlmChatResult, LlmSettings } from "../types";
import IconTitle from "./IconTitle";
import CardIntro from "./CardIntro";

/**
 * 설정 › 시험 — 사내 LLM 연동 시험 (TODO 471 · 457 의 첫걸음). 관리자(서버 PC)만.
 * 주소 · 모델 · API 키 · 켜기를 적고 [연결 시험](모델 목록) · 프롬프트를 보내 답을 받아 본다.
 * 키는 서버가 프로그램 폴더의 llm-config.json 에만 두고 화면에는 끝 네 글자만 돌려준다(백업에 섞이지 않음).
 */
/** 478 — part: "settings"(설정 › 연동 — 연결 설정 + [연결 시험]) · "chat"(설정 › 점검 — 프롬프트 보내 보기) */
export default function LlmTestCard({ part = "both" }: { part?: "settings" | "chat" | "both" } = {}) {
  const [stored, setStored] = useState<LlmSettings | null>(null);
  const [form, setForm] = useState({ enabled: false, url: "", model: "", timeout: "60", key: "" });
  const [busy, setBusy] = useState<"" | "save" | "models" | "chat">("");
  const [models, setModels] = useState<{ text: string; ok: boolean; names: string[]; ping?: { ok: boolean; model: string; message: string };
    unlisted?: string } | null>(null);
  const [system, setSystem] = useState("");
  const [prompt, setPrompt] = useState("");
  const [temperature, setTemperature] = useState("");
  const [maxTokens, setMaxTokens] = useState("");
  const [result, setResult] = useState<LlmChatResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const fill = (data: LlmSettings) => {
    setStored(data);
    setForm({ enabled: data.enabled, url: data.url, model: data.model, timeout: String(data.timeout), key: "" });
  };
  useEffect(() => {
    api.llmSettings().then(fill).catch((err: Error) => setError(err.message));
  }, []);

  const dirty = stored !== null && (form.enabled !== stored.enabled || form.url.trim() !== stored.url || form.model.trim() !== stored.model
    || form.timeout !== String(stored.timeout) || form.key.trim() !== "");

  const save = async (extra: { clear_key?: boolean } = {}) => {
    setBusy("save");
    try {
      const next = await api.saveLlmSettings({
        enabled: form.enabled, url: form.url.trim(), model: form.model.trim(), timeout: Number(form.timeout) || 60,
        ...(form.key.trim() ? { api_key: form.key.trim() } : {}), ...extra,
      });
      fill(next);
      notifyInfo(extra.clear_key ? "API 키를 지웠습니다." : "LLM 연결 설정을 저장했습니다.");
    } catch (err) {
      notifyError((err as Error).message);
    } finally {
      setBusy("");
    }
  };

  const testConnection = async () => {
    setBusy("models");
    setModels(null);
    try {
      const res = await api.llmModels();
      // 472 — 모델 칸이 비었으면 받은 목록으로 채운다(여럿이면 첫 번째 — 칸에서 고를 수 있다). 적어 둔 이름은 덮어쓰지 않고, 목록에 없으면 알린다
      const saved = stored?.model ?? "";
      if (!saved && res.models.length > 0) {
        setForm((now) => ({ ...now, model: res.models[0] }));
        notifyInfo(`모델 이름을 '${res.models[0]}'(으)로 채웠습니다${res.models.length > 1 ? " — 다른 모델은 칸에서 고르세요" : ""}. [저장]을 눌러 주세요.`);
      }
      setModels({ ok: true, names: res.models, ping: res.ping,
        unlisted: saved && res.models.length > 0 && !res.models.includes(saved) ? saved : undefined,
        text: `연결됨 · ${res.elapsed_ms.toLocaleString()}ms · 모델 ${res.models.length}개${res.models.length ? ` — ${res.models.slice(0, 8).join(", ")}` : ""}` });
    } catch (err) {
      setModels({ ok: false, names: [], text: (err as Error).message });
    } finally {
      setBusy("");
    }
  };

  const send = async () => {
    setBusy("chat");
    setResult(null);
    setError(null);
    try {
      setResult(await api.llmChat({
        prompt, system,
        temperature: temperature.trim() === "" ? null : Number(temperature),
        max_tokens: maxTokens.trim() === "" ? null : Number(maxTokens),
      }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
    }
  };

  if (!stored) return <section className="card"><p className="muted loading-line" role="status">{error ?? "불러오는 중…"}</p></section>;
  // 472 — [보내기]는 **저장된** 설정으로 보낸다. 칸을 고치고 저장하지 않았으면 잠그고 알린다(전에는 옛 값으로 나갔다)
  const canSend = stored.enabled && Boolean(stored.url) && prompt.trim() !== "" && busy === "" && !dirty;
  return (
    <>
      {part !== "chat" && (
      <section className="card llm-card" data-testid="llm-settings">
        <IconTitle icon={Bot}>사내 LLM 연결</IconTitle>
        <CardIntro id="llm-settings">
          OpenAI 호환 형식(<code>…/v1/chat/completions</code>)의 사내 LLM(Qwen 등)에 이 서버 PC 가 직접 요청합니다.
          주소는 <code>http://10.0.0.5:8000</code> · <code>…/v1</code> · <code>…/v1/chat/completions</code> 어느 모양이든 됩니다.
          설정과 API 키는 데이터 폴더 밖 <code>{stored.config_file}</code> 에만 두어 백업 · 내보내기에 섞이지 않고, 화면에는 키 끝 네 글자만 보입니다.
        </CardIntro>
        <label className="check-label llm-enable">
          <input type="checkbox" checked={form.enabled} data-testid="llm-enabled"
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })} />
          <span>LLM 연동 켜기 <span className="muted">— 끄면 프롬프트를 보내지 않습니다</span></span>
        </label>
        <div className="llm-grid">
          <label>LLM 주소
            <input value={form.url} placeholder="http://10.0.0.5:8000/v1" data-testid="llm-url"
              onChange={(e) => setForm({ ...form, url: e.target.value })} />
          </label>
          <label>모델 이름
            <input value={form.model} placeholder="비워 두면 [연결 시험]이 목록에서 채움" list="llm-model-options" data-testid="llm-model"
              onChange={(e) => setForm({ ...form, model: e.target.value })} />
            <datalist id="llm-model-options">{(models?.names ?? []).map((name) => <option key={name} value={name} />)}</datalist>
          </label>
          <label>API 키
            <input type="password" autoComplete="new-password" value={form.key} data-testid="llm-key"
              placeholder={stored.has_key ? `저장됨 ${stored.key_hint} — 바꿀 때만 적기` : "없으면 비워 두기"}
              onChange={(e) => setForm({ ...form, key: e.target.value })} />
          </label>
          <label>시간 제한(초)
            <input type="number" min={5} max={600} value={form.timeout} onChange={(e) => setForm({ ...form, timeout: e.target.value })} />
          </label>
        </div>
        {stored.endpoint && <p className="hint">보내는 곳: <code data-testid="llm-endpoint">{stored.endpoint}</code></p>}
        {models && <p className={models.ok ? "hint llm-ok" : "error"} data-testid="llm-models">{models.ok ? <Ico i={Check} /> : null}{models.text}</p>}
        {/* 472 — 목록만이 아니라 저장된 모델로 짧은 시험 호출(답 1토큰)까지 — 키의 모델 권한을 여기서 본다 */}
        {models?.ping && (
          <p className={models.ping.ok ? "hint llm-ok" : "error"} data-testid="llm-ping">
            {models.ping.ok
              ? <><Ico i={Check} />{`모델 호출 됨 — '${models.ping.model || "서버 기본"}' 으로 시험 문장을 보내 답을 받았습니다`}</>
              : <><Ico i={X} />{`모델 호출 실패 — ${models.ping.message}`}</>}
          </p>
        )}
        {models?.unlisted && (
          <p className="warn-text" data-testid="llm-unlisted">
            저장된 모델 '{models.unlisted}' 이(가) 받은 목록에 없습니다.{" "}
            {models.names.map((name) => (
              <button key={name} type="button" className="link-button" onClick={() => setForm((now) => ({ ...now, model: name }))}>
                '{name}'(으)로 바꾸기
              </button>
            ))}
          </p>
        )}
        <div className="form-actions">
          {stored.has_key && (
            <button type="button" className="ghost danger" disabled={busy !== ""}
              onClick={() => { if (window.confirm("저장된 API 키를 지울까요?")) void save({ clear_key: true }); }}>키 지우기</button>
          )}
          <button type="button" className="ghost" disabled={busy !== "" || !stored.url || dirty} title={dirty ? "먼저 저장해 주세요" : undefined}
            data-testid="llm-test" onClick={() => void testConnection()}>{busy === "models" ? "확인 중…" : "연결 시험"}</button>
          <button type="button" className="primary" disabled={busy !== "" || !dirty} data-testid="llm-save" onClick={() => void save()}>
            {busy === "save" ? "저장 중…" : "저장"}
          </button>
        </div>
      </section>

      )}
      {part !== "settings" && (
      <section className="card llm-card" data-testid="llm-chat">
        <IconTitle icon={MessageSquareText}>프롬프트 보내 보기</IconTitle>
        <p className="hint">보낸 프롬프트와 답은 어디에도 저장하지 않습니다(이 화면에서만 보임). 주간 이슈 요약 · 메일 정리 프롬프트를 붙여 넣어 답을 견주어 보세요.</p>
        {!stored.enabled && <p className="warn-text" data-testid="llm-off">LLM 연동이 꺼져 있습니다 — 설정 › 연동에서 켜고 저장해야 보낼 수 있습니다.</p>}
        {stored.enabled && dirty && <p className="warn-text" data-testid="llm-unsaved">위 연결 설정에 저장하지 않은 고침이 있습니다 — [저장]한 뒤 보내 주세요(보내기는 저장된 설정을 씁니다).</p>}
        <label><span>시스템 프롬프트 <span className="muted">(선택 — 역할 · 말투 · 형식)</span></span>
          <textarea rows={2} className="llm-system" value={system} placeholder="예: 너는 제조 AX 팀의 주간 보고를 정리하는 비서다. 한국어 개조식으로 답한다."
            onChange={(e) => setSystem(e.target.value)} />
        </label>
        <label>프롬프트
          <textarea rows={8} className="llm-prompt" value={prompt} data-testid="llm-prompt" placeholder="보낼 내용을 적거나 붙여 넣습니다."
            onChange={(e) => setPrompt(e.target.value)}
            onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && canSend) { e.preventDefault(); void send(); } }} />
        </label>
        <div className="llm-options">
          <label>temperature <input type="number" min={0} max={2} step={0.1} value={temperature} placeholder="기본" onChange={(e) => setTemperature(e.target.value)} /></label>
          <label>최대 토큰 <input type="number" min={1} max={32000} value={maxTokens} placeholder="기본" onChange={(e) => setMaxTokens(e.target.value)} /></label>
          <span className="muted">{prompt.length.toLocaleString()}자 · Ctrl+Enter 로 보내기</span>
          <span className="grow" />
          <button type="button" className="primary" disabled={!canSend} data-testid="llm-send" onClick={() => void send()}>
            {busy === "chat" ? "답을 기다리는 중…" : "보내기"}
          </button>
        </div>
        {error && <p className="error" data-testid="llm-error">{error}</p>}
        {result && (
          <div className="llm-result" data-testid="llm-result">
            <div className="llm-result-head">
              <span className="muted">
                {result.sent_model !== undefined && `보낸 모델 ${result.sent_model || "(서버 기본)"} · `}{result.model} · {(result.elapsed_ms / 1000).toFixed(1)}초
                {result.usage?.total_tokens != null && ` · 토큰 ${result.usage.prompt_tokens ?? "?"} + ${result.usage.completion_tokens ?? "?"} = ${result.usage.total_tokens}`}
                {result.finish_reason && ` · 종료 사유 ${result.finish_reason}`}
              </span>
              <span className="grow" />
              <button type="button" className="ghost small" onClick={async () => notifyInfo(await copyText(result.text) ? "답을 복사했습니다." : "복사하지 못했습니다.")}>답 복사</button>
            </div>
            <pre className="llm-output" data-testid="llm-output">{result.text}</pre>
            <details className="llm-raw">
              <summary>원문 응답(JSON)</summary>
              <pre>{result.raw}</pre>
            </details>
          </div>
        )}
      </section>
      )}
    </>
  );
}

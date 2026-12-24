import { NO_CHANGE } from "../unsaved";
import { useEffect, useState } from "react";
import { api } from "../api";
import { useEditedUnsaved } from "../util";
import CardIntro from "./CardIntro";
import { Sparkles } from "lucide-react";
import IconTitle from "./IconTitle";
import { useNotifyError } from "../notify";
import { AI_LEVELS, aiKey, type AiLevel } from "../aiLevels";

/**
 * AI 요약 프롬프트의 앞뒤에 붙일 글 (TODO 71).
 *
 * **이 도구는 AI 를 부르지 않는다.** 인터넷이 차단된 사내 PC 에서 돌기도 하고,
 * 과제 내용을 어디로 보낼지는 사람이 정할 일이기도 하다. 여기서 정한 글은
 * 보고 편집 화면의 [AI 요약 프롬프트]가 만들어 주는 글의 맨 앞과 맨 뒤에 붙는다.
 */
export default function AiPromptCard() {
  // 458 — 서식 세 벌(실 · 본부 · 전사 주요업무). 실은 예전 두 칸 그대로
  type Texts = Record<string, string>;
  const keys = AI_LEVELS.flatMap((item) => [aiKey(item.key, "prefix"), aiKey(item.key, "suffix")]);
  const [level, setLevel] = useState<AiLevel>("sil");
  const [texts, setTexts] = useState<Texts>({});
  const [fallbacks, setFallbacks] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const setError = useNotifyError(); // 351 — 실행 오류는 화면 아래 알림 한 곳으로
  // 마지막으로 불러온 글 — 고치다 메뉴를 누르면 묻는다 (TODO 211 ②)
  const [saved, setSaved] = useState<Texts | null>(null);
  const edited = useEditedUnsaved("settings:ai-prompt", texts, saved, busy);
  const pick = (from: Record<string, unknown>): Texts => Object.fromEntries(keys.map((key) => [key, String(from[key] ?? "")]));
  const prefix = texts[aiKey(level, "prefix")] ?? "";
  const suffix = texts[aiKey(level, "suffix")] ?? "";
  const setText = (part: "prefix" | "suffix", value: string) => setTexts((prev) => ({ ...prev, [aiKey(level, part)]: value }));
  const setPrefix = (value: string) => setText("prefix", value);
  const setSuffix = (value: string) => setText("suffix", value);

  useEffect(() => {
    api
      .settings()
      .then((s) => {
        const loaded = pick(s as unknown as Record<string, unknown>);
        setTexts(loaded);
        setSaved(loaded);
      })
      .catch(() => undefined);
    api.settingsDefaults().then((d) => setFallbacks(d.ai_prompt_prefixes ?? { sil: d.ai_prompt_prefix })).catch(() => undefined);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const result = await api.saveSettings(texts as never);
      const loaded = pick(result as unknown as Record<string, unknown>);
      setTexts(loaded);
      setSaved(loaded);
      setNotice("저장했습니다.");
      window.setTimeout(() => setNotice(null), 3000);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card wide ai-prompt-card">
      <IconTitle icon={Sparkles}>AI 요약 프롬프트</IconTitle>
      <CardIntro id="ai-prompt">
        보고 편집 화면의 <b>[AI 요약 프롬프트]</b>가 만들어 주는 글의 <b>맨 앞과 맨 뒤</b>에 붙습니다.{" "}
        <b>실 · 본부 · 전사 주요업무</b> 서식을 따로 적고, 보고 편집에서 서식을 골라 씁니다.
        쓰시던 프롬프트를 그대로 넣으면 됩니다. 위를 비우면 기본 지시문을 씁니다.
        <br />
        <b>이 도구는 AI 를 부르지 않습니다.</b> 붙여넣기 좋은 글을 만들어 줄 뿐이고, 어디에 넣을지는
        직접 정하십니다. 밖으로 나가는 것은 없습니다.
      </CardIntro>

      {/* 458 — 보고 체계(팀 → 실 → 본부 → 전사)마다 말투 · 분량이 달라 서식을 셋으로. 보고 편집의 [AI 요약 프롬프트]에서 고른다 */}
      <div className="view-switch ai-level-switch" role="tablist" aria-label="서식" data-testid="ai-level-switch">
        {AI_LEVELS.map((item) => (
          <button key={item.key} type="button" role="tab" aria-selected={level === item.key}
            className={level === item.key ? "active" : "ghost"} onClick={() => setLevel(item.key)}>
            {item.label}
          </button>
        ))}
      </div>

      <label className="stack-label">
        앞에 붙일 글 — 지시문
        <textarea
          className="template-box"
          value={prefix}
          onChange={(event) => setPrefix(event.target.value)}
          placeholder={fallbacks[level] ?? ""}
          spellCheck={false}
        />
      </label>

      <label className="stack-label">
        뒤에 붙일 글 — 없으면 비워 둡니다
        <textarea
          className="template-box short"
          value={suffix}
          onChange={(event) => setSuffix(event.target.value)}
          placeholder="예: 표로 정리해 주세요."
          spellCheck={false}
        />
      </label>

      <p className="hint">
        두 글 사이에는 <b>과제명·과제번호·보고일·포함 기간·피보고자</b>, <b>과제 상세 정보</b>(상태·기간·담당·유관부서·효과·앞뒤 과제 등 적은 칸만), <b>과제 개요</b>, 진행 내용이 자동으로 들어갑니다. 상세 정보와 개요는 참고용이라, 요약은 진행 내용을 중심으로 쓰라는 안내가 함께 붙습니다.
      </p>
      {notice && <p className="hint notice">{notice}</p>}
      <div className="form-actions">
        <button className="ghost" disabled={!prefix} onClick={() => setPrefix("")}>
          기본 지시문으로
        </button>
        <button disabled={busy || !edited} title={edited ? undefined : NO_CHANGE} onClick={() => void save()}>
          {busy ? "저장 중…" : "저장"}
        </button>
      </div>
    </div>
  );
}

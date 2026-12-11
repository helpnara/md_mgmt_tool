import TitleIcon from "./TitleIcon";
import { ChartColumn, NotebookPen, Target } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { experienceLink, personLink, screenLink } from "../nav";
import type { MyGrowth } from "../types";

/**
 * 426 D — 팀원 홈 [나의 성장] 탭. 이 탭을 열 때만 `/api/projects/my-growth` 를 한 번 부른다(홈 첫 화면 빠르기와 무관).
 *
 * * 올해 나의 숫자 — 연말 회고 카드 · 내 이력과 같은 셈(일지 · 보고 · 마친 과제 · 역량 활동 · 새로 쓴 기술).
 * * 올해 육성 목표 — 팀장이 면담에서 적은 것(본인은 보기만). 시작 전이면 423 의 까닭 한 줄.
 * * 면담에서 내가 하기로 한 것 · 다음 면담일 — 고치는 것은 팀장(면담은 보기만, 233 ⑤).
 * * 경험 정리 할 것 — 초안 · 구조화(확정 전이라 역량으로 아직 안 셈). 자기 경험은 고칠 수 있다(262).
 */
export default function MyGrowthCard() {
  const [data, setData] = useState<MyGrowth | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.myGrowth().then(setData).catch((err: Error) => setError(err.message));
  }, []);
  if (error) return <div className="card"><p className="error">{error}</p></div>;
  if (!data) return <div className="card"><p className="muted loading-line" role="status">불러오는 중…</p></div>;
  const n = data.numbers;
  const tiles: [string, number | undefined][] = [
    ["일지", n.entries], ["보고", n.reports], ["맡은 과제", n.projects], ["마친 과제", n.done], ["역량 활동", n.activities], ["새로 쓴 기술", n.new_skills],
  ];
  return (
    <div className="my-growth" data-testid="my-growth">
      <section className="card my-box" data-testid="my-growth-numbers">
        <h3><TitleIcon icon={ChartColumn} />{data.year}년 나의 숫자</h3>
        <p className="hint">올해 내가 한 일 — 연말 회고 카드 · <a href={personLink(data.name)}>내 이력</a>과 같은 셈입니다. 다른 사람과 견주지 않습니다.</p>
        <div className="my-numbers">
          {tiles.map(([label, value]) => (
            <div key={label}><b>{value ?? 0}</b><span>{label}</span></div>
          ))}
        </div>
        {data.new_skills.length > 0 && (
          <p className="hint my-new-skills">올해 처음 쓴 기술 · 역량 — {data.new_skills.map((s) => <span key={s} className="tag">{s}</span>)}</p>
        )}
      </section>

      <div className="my-cols">
        <div className="my-col">
          <section className="card my-box" data-testid="my-growth-goals">
            <h3><TitleIcon icon={Target} />올해 육성 목표</h3>
            <p className="hint">면담에서 팀장과 정한 목표입니다. 그 역량이 붙은 경험을 구조화 · 확정하면 "시작함" 으로 바뀝니다.</p>
            {data.goals.length === 0 ? (
              <p className="muted">올해 육성 목표가 아직 없습니다 — 다음 면담에서 팀장과 정합니다.</p>
            ) : (
              <ul className="growth-list">
                {data.goals.map((g) => (
                  <li key={g.skill}>
                    <b>{g.skill}</b> <span className="muted">{g.way}{g.note ? ` · ${g.note}` : ""}</span>
                    {g.mark ? <span className={`tag ${g.mark === "이룸" ? "growth-done" : ""}`}>{g.mark}</span>
                      : g.started ? <span className="tag growth-started">시작함 · 경험 {g.experiences}{g.confirmed ? ` · 확정 ${g.confirmed}` : ""}</span>
                      : <span className="tag">시작 전</span>}
                    {!g.mark && !g.started && g.why && (
                      <span className={`growth-why why-${g.why.kind}`} data-testid="growth-why">
                        {g.why.text}
                        {g.why.link && <> · <a href={experienceLink(g.why.link.id)}>{g.why.link.title}</a></>}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <p className="hint my-followup-head">
              <b>면담에서 내가 하기로 한 것 {data.followups_total}</b>
              {data.next_meeting && <> · 다음 면담 <b data-testid="my-next-meeting">{data.next_meeting}</b></>}
            </p>
            {data.followups.length === 0 ? (
              <p className="muted">남은 것이 없습니다.</p>
            ) : (
              <ul className="home-stale my-followups" data-testid="my-followups">
                {data.followups.map((f) => (
                  <li key={`${f.meeting_id}-${f.index}`}>
                    <span className="due">{f.date} 면담</span>
                    <span>{f.text}</span>
                  </li>
                ))}
              </ul>
            )}
            <p className="hint"><a href={screenLink("skills", { tab: "meetings", person: data.name })}>내 면담 기록 보기 →</a> 했으면 면담에서 팀장이 체크합니다.</p>
          </section>
        </div>
        <div className="my-col">
          <section className="card my-box" data-testid="my-growth-tidy">
            <h3><TitleIcon icon={NotebookPen} />경험 정리 할 것 {data.tidy_total}</h3>
            <p className="hint">
              초안 {data.tidy_counts["초안"]} · 구조화 {data.tidy_counts["구조화"]} — 구조화 · 확정이 되어야 역량으로 셉니다. 확정은 팀장이 합니다.
            </p>
            {data.tidy.length === 0 ? (
              <p className="muted">정리할 경험이 없습니다 — 마친 과제의 회고를 적으면 <a href={personLink(data.name)}>내 이력</a>에서 경험 초안이 됩니다.</p>
            ) : (
              <ul className="home-stale my-tidy" data-testid="my-tidy">
                {data.tidy.map((t) => (
                  <li key={t.id}>
                    <span className={t.status === "초안" ? "tag tag-warn" : "tag"}>{t.status}</span>
                    <a href={experienceLink(t.id)}>{t.title}</a>
                    <span className="grow" />
                    {t.open_count > 0 && <span className="muted">물을 것 {t.open_count}</span>}
                  </li>
                ))}
              </ul>
            )}
            {data.tidy_total > data.tidy.length && <p className="hint">그 밖 {data.tidy_total - data.tidy.length}건은 <a href={personLink(data.name)}>내 이력</a>의 경험에서 봅니다.</p>}
          </section>
        </div>
      </div>
    </div>
  );
}

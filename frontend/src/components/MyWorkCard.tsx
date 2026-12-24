import TitleIcon from "./TitleIcon";
import { formatDateTime } from "../util";
import { CalendarClock, ClipboardCheck, Flag, FolderKanban, ListChecks, MessageSquare } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api } from "../api";
import { listLink, personLink, projectLink, screenLink } from "../nav";
import { withoutDue } from "../mdEdit";
import { DiffLines, diffCounts } from "./EditChanges";
import { isMember } from "../me";
import { isReadonly } from "../readonly";
import type { EditDiff, Meta, MyTask, MyWork, MyWorkProject } from "../types";
import StatusBadge from "./StatusBadge";

/**
 * 팀원의 내 할 일 (TODO 242 C1 · C2 · C3 → 426 다시 짜기) — 팀원 PC 의 홈 [할 일] 자리. 팀장 PC 는 지금처럼 팀 중심(242-3).
 *
 * * 426 — 맨 위 **숫자 띠** 다섯 칸(답할 메모 · 지시 / 일지 쓸 때 / 다음 보고 / 7일 안 마감 / 이번 주 할 일). 누르면 그 상자로 옮기고 깜빡인다.
 * * 왼쪽 — 내 진행 과제 · **이번 주 할 일**(글 속 날짜를 기한으로, 여기서 바로 체크). 오른쪽 — **보고 준비** · **내 일에 온 반응** · 마친 과제.
 * * 내 진행 과제 — 일지가 필요한 것 먼저, 그다음 마감이 가까운 것. 줄마다 [일지 쓰기] 로 새 일지 편집기가 열린 채 간다.
 * * 팀장의 인정 한 줄 — 이 사람과 팀장에게만 보인다. 2주 안의 것은 "새" 딱지.
 * * 순위 · 다른 팀원과의 비교는 만들지 않는다(242 지키는 선). 비어 있는 상자는 세우지 않는다.
 */
export default function MyWorkCard({ meta }: { meta: Meta }) {
  const [work, setWork] = useState<MyWork | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [taskError, setTaskError] = useState<string | null>(null);
  const [busyTask, setBusyTask] = useState<string | null>(null);
  const [guessOpen, setGuessOpen] = useState<string | null>(null);
  const load = useCallback(() => {
    api.myWork().then(setWork).catch((err: Error) => setError(err.message));
  }, []);
  useEffect(load, [load]);

  // 팀원 PC 도 몸에 readonly 가 걸린다(담당 과제만 쓰기) — 할 일 체크는 담당 과제 것이라 팀원에게는 연다. 막는 것은 서버
  const viewerOnly = isReadonly() && !isMember();
  if (error) return <div className="card my-work"><p className="error">{error}</p></div>;
  if (!work) return <div className="card my-work"><p className="muted loading-line" role="status">불러오는 중…</p></div>;

  const stale = work.projects.filter((item) => item.stale).length;
  const tasks = work.tasks ?? [];
  const tasksTotal = work.tasks_total ?? tasks.length;
  const memos = work.memos_open ?? [];
  const feedbackTotal = work.feedback_open?.total ?? 0;
  const frozen = work.reactions?.frozen ?? [];
  const othersEntries = work.reactions?.entries ?? [];
  const leaderChanges = work.reactions?.changes ?? [];
  // 514 B4 — 내 일지 · 메모 · 답에 남이 누른 👍
  const likesGot = work.reactions?.likes ?? [];
  // 보고 준비 — "보고 불필요" 가 아닌 진행중 · 검토중 과제. 마지막 보고 뒤 일지가 있으면 준비됨
  const reportable = work.projects.filter((item) => item.report && ACTIVE.includes(item.status));
  const unready = reportable.filter((item) => (item.report?.unreported_entries ?? 0) === 0);
  const dueProjects = work.projects.filter((item) => item.days_left !== null && item.days_left <= 7);
  const dueTasks = tasks.filter((item) => item.days_left !== null && item.days_left <= 7);
  const overdueTasks = tasks.filter((item) => item.days_left !== null && item.days_left < 0).length;
  const nextReportDays = work.next_report_date ? daysUntil(work.next_report_date) : null;
  const dueText = (days: number | null) =>
    days === null ? null : days < 0 ? `마감 ${-days}일 지남` : days === 0 ? "오늘 마감" : `D-${days}`;
  const reactionCount = work.praises.filter((item) => item.new).length + memos.length + feedbackTotal + frozen.length + othersEntries.length + leaderChanges.length + likesGot.length;

  async function markDue(task: MyTask, action: "confirm" | "none") {
    if (!task.project_id) return;
    setBusyTask(taskKey(task));
    setTaskError(null);
    try {
      await api.taskDue(task.from_project ?? task.project_id, { entry_id: task.entry_id, line: task.line, text: task.text, action });
      setGuessOpen(null);
      load();
    } catch (err) {
      setTaskError((err as Error).message);
    } finally {
      setBusyTask(null);
    }
  }

  async function check(task: MyTask) {
    if (!task.project_id) return;
    const key = taskKey(task);
    setBusyTask(key);
    setTaskError(null);
    try {
      if (task.from_project) {
        await api.closeCarried(task.project_id, { source_project: task.from_project, entry_id: task.entry_id, line: task.line, text: task.text, action: "done" });
      } else {
        await api.taskDone(task.project_id, { entry_id: task.entry_id, line: task.line, text: task.text });
      }
      load();
    } catch (err) {
      setTaskError((err as Error).message);
      load();
    } finally {
      setBusyTask(null);
    }
  }

  return (
    <div className="my-work my-home" data-my-work>
      <h2 className="my-home-title">
        {work.name} 님의 할 일
        {stale > 0 && <span className="hint"> · 일지를 쓸 때가 된 과제 {stale}건</span>}
      </h2>
      {/* 426 A — 숫자 띠. 누르면 그 상자로 */}
      <div className="ts-kpis my-kpis" data-testid="my-kpis">
        <Kpi target="my-box-reactions" tone={memos.length + feedbackTotal > 0 ? "danger" : ""} value={memos.length + feedbackTotal}
          label="답할 메모 · 지시" sub={`메모 ${memos.length} · 지시 ${feedbackTotal}`} />
        <Kpi target="my-box-projects" tone={stale > 0 ? "warn" : ""} value={stale} label="일지 쓸 때 된 과제"
          sub={stale > 0 ? `${work.stale_days}일 넘게 일지 없음` : "모두 최근에 씀"} />
        <Kpi target="my-box-report" value={nextReportDays === null ? "—" : nextReportDays <= 0 ? "오늘" : `D-${nextReportDays}`}
          label="다음 보고" sub={work.next_report_date ? `${nextReportText(work.next_report_date)} · 준비 안 된 과제 ${unready.length}` : "보고일 없음"} />
        <Kpi target={dueTasks.length > 0 ? "my-box-tasks" : "my-box-projects"} tone={dueProjects.length + dueTasks.length > 0 ? "warn" : ""}
          value={dueProjects.length + dueTasks.length} label="7일 안 마감" sub={`할 일 ${dueTasks.length} · 과제 ${dueProjects.length}`} />
        <Kpi target="my-box-tasks" value={tasksTotal} label="남은 할 일" sub={overdueTasks > 0 ? `기한 지난 것 ${overdueTasks}` : "내 과제의 체크 안 한 할 일"} />
      </div>

      <div className="my-cols">
        <div className="my-col">
          <section className="card my-box" data-testid="my-box-projects">
            <h3><TitleIcon icon={FolderKanban} />내 진행 과제 {work.projects.length}건</h3>
            <p className="hint">
              지금 담당인 끝나지 않은 과제. 진행중인데 일지가 {work.stale_days}일 넘게 없으면 알려 드립니다.
              {/* 337 — 팀장이 보고 초안을 쓰기 전에 일지를 채울 수 있게 */}
              {work.next_report_date && (
                <> 다음 보고일은 <b data-testid="my-next-report">{nextReportText(work.next_report_date)}</b>입니다.</>
              )}
            </p>
            {/* 513 — 시작일이 지났는데 아직 예정인 내 과제. 상태는 팀장이 바꾼다 — 알리기만 */}
            {work.projects.some((item) => item.start_overdue) && (
              <p className="hint warn-text" data-testid="my-start-overdue">
                시작일이 지났는데 아직 <b>예정</b>인 과제: {work.projects.filter((item) => item.start_overdue).map((item) => `${item.title}(${item.start_date})`).join(", ")}
                {" "}— 시작했으면 팀장에게 알려 주세요(상태는 팀장이 바꿉니다).
              </p>
            )}
            {work.projects.length === 0 ? (
              <p className="muted">지금 맡은 진행 과제가 없습니다 — <a href={listLink({ owner: work.name, year: "all" })}>지난 과제까지 보기 →</a></p>
            ) : (
              <ul className="my-projects">
                {work.projects.map((item) => (
                  <li key={item.id} className={item.stale ? "my-project stale" : "my-project"} data-project={item.id}>
                    <StatusBadge status={item.status} meta={meta} />
                    <a href={projectLink(item.id)} className="my-project-title">{item.title}</a>
                    {item.role && <span className="muted">{item.role}</span>}
                    <span className="grow" />
                    <span className="muted my-last-entry">
                      {item.last_entry ? `마지막 일지 ${item.days_since_entry === 0 ? "오늘" : `${item.days_since_entry}일 전`}` : "일지 없음"}
                    </span>
                    <span className="muted my-report-state" data-testid="my-report-state">{reportStateText(item.report)}</span>
                    {(item.open_tasks ?? 0) > 0 && (
                      <a className="muted my-open-tasks" href={projectLink(item.id)} title="일지 · 개요에 체크하지 않은 할 일 — 과제 머리의 [남은 할 일]에서 봅니다">
                        남은 할 일 {item.open_tasks}
                      </a>
                    )}
                    {dueText(item.days_left) && (
                      <span className={item.days_left !== null && item.days_left < 0 ? "due due-danger" : item.days_left !== null && item.days_left <= 7 ? "due due-warn" : "due"}>
                        {dueText(item.days_left)}
                      </span>
                    )}
                    <a className="button-link ghost small" href={projectLink(item.id, { draft: "entry-new" })}>
                      일지 쓰기
                    </a>
                    {item.stale && (
                      <span className="my-stale-note">
                        일지를 쓸 때가 됐어요 —{" "}
                        {item.last_entry ? `마지막 일지가 ${item.days_since_entry}일 전입니다` : `시작한 지 ${item.days_since_entry}일, 아직 일지가 없습니다`}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>

          {/* 426 A — 이번 주 할 일: 내 과제들의 체크 안 한 할 일을 한데, 기한 있는 것 먼저 */}
          <section className="card my-box" data-testid="my-box-tasks">
            <h3><TitleIcon icon={ListChecks} />남은 할 일 {tasksTotal}</h3>
            <p className="hint">
              내 과제의 일지 · 개요에서 체크하지 않은 할 일입니다. 서식 띠 [기한]으로 단 기한(~12/10) — 없으면 글 속 날짜 — 이 있으면 앞에 둡니다.
              {!viewerOnly && " 체크하면 그 일지에 바로 적힙니다."}
            </p>
            {taskError && <p className="form-error" role="alert">{taskError}</p>}
            {tasks.length === 0 ? (
              <p className="muted">남은 할 일이 없습니다. 일지에 <code>- [ ] 할 일</code> 로 적으면 여기 모입니다.</p>
            ) : (
              <ul className="my-tasks" data-testid="my-tasks">
                {tasks.map((task) => {
                  const key = taskKey(task);
                  const canCheck = task.can_check && !viewerOnly;
                  return (
                    <li key={key} className="my-task">
                      <input
                        type="checkbox"
                        className="task-box"
                        checked={false}
                        disabled={!canCheck || busyTask !== null}
                        aria-label={`${task.text} 체크`}
                        title={canCheck ? "체크하면 그 일지(개요)의 이 줄에 [x] 로 적습니다" : `${task.author || "다른 사람"}이 쓴 일지의 할 일 — 그 사람이나 팀장이 체크합니다`}
                        onChange={() => void check(task)}
                      />
                      <span className="my-task-text">{withoutDue(task.text)}</span>
                      <span className="grow" />
                      <a className="muted my-task-where" href={projectLink(task.project_id ?? "", task.entry_id ? { entry: task.entry_id } : undefined)}>
                        {task.project_title}{task.from_project ? ` · ${task.from_project} ${task.from_title ?? ""} 에서 넘어옴` : task.entry_id ? "" : " · 개요"}
                      </a>
                      {/* 437 — 추정(글 속 날짜만) 기한은 흐린 딱지, 누르면 [기한으로 확정] · [기한 아님] */}
                      {task.due && !task.due_certain && canCheck && !task.from_project ? (
                        <button type="button" className={`${dueClass(task.days_left)} due-guess`} data-testid="due-guess"
                          title="글 속 날짜를 기한으로 짐작했습니다 — 눌러서 확정하거나 기한이 아니라고 정합니다"
                          onClick={() => setGuessOpen(guessOpen === key ? null : key)}>{dueLabel(task)} · 추정</button>
                      ) : (
                        <span className={`${dueClass(task.days_left)}${task.due && !task.due_certain ? " due-guess" : ""}`}>
                          {dueLabel(task)}{task.due && !task.due_certain ? " · 추정" : ""}
                        </span>
                      )}
                      {guessOpen === key && (
                        <span className="due-guess-actions">
                          <button type="button" className="ghost small" disabled={busyTask !== null} onClick={() => void markDue(task, "confirm")}>기한으로 확정 ({task.due_label})</button>
                          <button type="button" className="ghost small" disabled={busyTask !== null} onClick={() => void markDue(task, "none")}>기한 아님</button>
                        </span>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
            {tasksTotal > tasks.length && <p className="hint">그 외 {tasksTotal - tasks.length}건은 과제마다 [남은 할 일]에서 봅니다.</p>}
          </section>
        </div>

        <div className="my-col">
          {/* 426 B — 보고 준비: 다음 보고일 전에 일지가 필요한 과제 */}
          {reportable.length > 0 && (
            <section className="card my-box" data-testid="my-box-report">
              <h3><TitleIcon icon={CalendarClock} />보고 준비{work.next_report_date ? ` — ${nextReportText(work.next_report_date)} 보고` : ""}</h3>
              <p className="hint">팀장이 보고 초안을 쓰기 전에, 지난 보고 뒤 한 일을 일지로 남겨 주세요.</p>
              <ul className="my-report-ready">
                {[...unready, ...reportable.filter((item) => !unready.includes(item))].map((item) => {
                  const ready = !unready.includes(item);
                  return (
                    <li key={item.id}>
                      <span className={ready ? "tag tag-ok" : "tag tag-warn"}>{ready ? "준비됨" : "일지 필요"}</span>
                      <a href={projectLink(item.id)}>{item.title}</a>
                      <span className="grow" />
                      <span className="muted">
                        {ready ? `보고 뒤 일지 ${item.report!.unreported_entries}건` : item.report!.never_reported ? "아직 보고 안 함 · 일지 없음" : "지난 보고 뒤 일지 없음"}
                      </span>
                      {!ready && <a className="button-link ghost small" href={projectLink(item.id, { draft: "entry-new" })}>일지 쓰기</a>}
                    </li>
                  );
                })}
              </ul>
            </section>
          )}

          {/* 465 — 내가 검토 담당인, 아직 판정 전인 접수 — 오래 검토하지 않은 것 먼저 */}
          {(work.reviews?.length ?? 0) > 0 && (
            <section className="card my-box" data-testid="my-box-reviews">
              <h3><TitleIcon icon={ClipboardCheck} />검토할 접수 {work.reviews!.length}건</h3>
              <p className="hint">팀장이 나를 검토 담당으로 정한 접수. 검토기록 · 첨부 · 사전점검 · 요청 내용을 적습니다(판정 · 승격은 팀장).</p>
              <ul className="home-stale home-reviews">
                {work.reviews!.map((item) => (
                  <li key={item.id}>
                    <span className="due">{item.last_log_date ? `검토 ${item.last_log_date.slice(5)}` : "검토 전"}</span>
                    <a href={screenLink(`intakes/${item.id}`)}>{item.title}</a>
                    <span className="muted">{item.status_label}{item.leader_team ? ` · ${item.leader_team}` : ""}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {/* 426 C — 내 일에 온 반응: 인정 한 줄 · 메모 · 지시 · 확정된 보고 · 남이 쓴 일지 */}
          <section className="card my-box" data-testid="my-box-reactions">
            <h3><TitleIcon icon={MessageSquare} />내 일에 온 반응</h3>
            <p className="hint">최근 2주 — 팀장의 한 줄 · 질문 · 지시, 확정된 보고, 팀장이 내 과제를 고친 것(상태 · 일정 · 개요 · 내 역할), 다른 사람이 쓴 일지, 내 일지 · 답에 받은 👍. 인정 한 줄은 나와 팀장에게만 보입니다.</p>
            {reactionCount === 0 && work.praises.length === 0 && <p className="muted">새 반응이 없습니다.</p>}
            {work.praises.length > 0 && (
              <div className="my-praise">
                <p className="hint"><b>팀장이 남긴 한 줄</b></p>
                <ul>
                  {work.praises.map((item) => (
                    <li key={`${item.project_id}-${item.praise_at}`}>
                      {item.new && <span className="tag new-tag">새</span>}
                      <span className="praise-text">“{item.praise}”</span>
                      <a href={projectLink(item.project_id)} className="muted">{item.title}</a>
                      {item.praise_at && <span className="muted"> · {item.praise_at}</span>}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {/* 370 — 내 과제 일지에 팀장이 남긴 메모(질문). 일지의 [답하기]로 답하면 내려간다 */}
            {memos.length > 0 && (
              <>
                <p className="hint"><b>답할 메모 {memos.length}건</b> — 그 메모의 <b>[답하기]</b>로 답해 주세요(메모마다 따로 답합니다).</p>
                <ul className="home-stale my-memos" data-testid="my-memos">
                  {memos.map((item) => (
                    <li key={`${item.entry_id}-${item.index ?? 0}`}>
                      <span className="due">{item.memo_date}</span>
                      <a href={projectLink(item.project_id, { entry: item.entry_id })}>{item.project_title} · {item.entry_title}</a>
                      <span className="muted feedback-text">“{item.memo}”</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
            {/* 334 — 내 과제에 받은 지시 중 아직 답하지 않은 것 */}
            {feedbackTotal > 0 && (
              <>
                <p className="hint"><b>답하지 않은 지시사항 {feedbackTotal}건</b> — 다음 일지 · 보고에 반영해 주세요.</p>
                <ul className="home-stale my-feedback" data-testid="my-feedback">
                  {work.feedback_open!.items.map((item) => (
                    <li key={item.id}>
                      <span className="due">{item.report_date}</span>
                      <a href={projectLink(item.project_id, { report: item.id })}>{item.project_title}</a>
                      <span className="muted feedback-text">{item.feedback}</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
            {(frozen.length > 0 || othersEntries.length > 0 || leaderChanges.length > 0 || likesGot.length > 0) && (
              <ul className="home-stale my-reactions" data-testid="my-reactions">
                {frozen.map((item) => (
                  <li key={`r${item.id}`}>
                    <span className="tag tag-ok">보고 확정</span>
                    <a href={projectLink(item.project_id, { report: item.id })}>{item.project_title}</a>
                    <span className="muted">{item.report_date} 보고 · {formatDateTime(item.frozen_at)} 확정</span>
                  </li>
                ))}
                {/* 427 — 팀장 쪽이 내 과제를 고친 것 */}
                {leaderChanges.map((item) => (
                  <li key={`c${item.project_id}-${item.action}-${item.date}`} data-testid="my-change">
                    <span className="tag tag-warn">{item.action}</span>
                    <a href={projectLink(item.project_id)}>{item.project_title}</a>
                    <span className="muted">
                      {item.detail ? `${item.detail} · ` : ""}{item.by || "팀장"} · {item.date}{item.count > 1 ? ` · ${item.count}번` : ""}
                    </span>
                    {/* 435 — 개요 수정은 바뀐 줄을 그 자리에서 */}
                    {item.diff && <ChangeDiff params={item.diff} />}
                  </li>
                ))}
                {/* 514 B4 — 내 일지 · 메모 · 답에 남이 누른 👍(같은 일지 · 메모는 한 줄) */}
                {likesGot.map((item) => (
                  <li key={`l${item.entry_id}-${item.memo ?? ""}`} data-testid="my-like">
                    <span className="tag">👍</span>
                    <a href={projectLink(item.project_id, { entry: item.entry_id })}>{item.project_title} · {item.entry_title}</a>
                    <span className="muted">
                      {item.memo ? `“${item.memo}” · ` : ""}{item.names.join(" · ")} · {item.date}
                    </span>
                  </li>
                ))}
                {othersEntries.map((item) => (
                  <li key={`e${item.id}`}>
                    <span className="tag">새 일지</span>
                    <a href={projectLink(item.project_id, { entry: item.id })}>{item.project_title} · {item.title}</a>
                    <span className="muted">{item.author} · {item.date}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {((work.recent_done?.length ?? 0) > 0 || work.retro_due.length > 0) && (
            <section className="card my-box" data-testid="my-box-done">
              <h3><TitleIcon icon={Flag} />마친 과제</h3>
              {/* 최근 마친 내 과제 (TODO 244 A4) — 끝난 지 30일 안 */}
              {(work.recent_done?.length ?? 0) > 0 && (
                <>
                  <p className="hint"><b>최근 마친 과제 {work.recent_done!.length}건</b> — 수고하셨습니다. [담당과 역할]에 마친 과제 요약이 있습니다.</p>
                  <ul className="home-stale my-recent-done">
                    {work.recent_done!.map((item) => (
                      <li key={item.id}>
                        <span className="due">완료 {item.completed_at}</span>
                        <a href={projectLink(item.id)}>{item.title}</a>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {work.retro_due.length > 0 && (
                <>
                  <p className="hint"><b>회고를 적을 과제 {work.retro_due.length}건</b> — 끝난 내 과제(1년 안) 가운데 회고(내가 한 일 · 결과)가 빈 것.</p>
                  <ul className="home-stale home-retro">
                    {work.retro_due.slice(0, 5).map((item) => (
                      <li key={item.id}>
                        <span className="due">완료 {item.completed_at}</span>
                        <a href={projectLink(item.id, { retro: "me" })}>{item.title}</a>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </section>
          )}
        </div>
      </div>
      <p className="my-work-links">
        <a href={personLink(work.name)}>내 이력 →</a>
        <a href={listLink({ owner: work.name, year: "all" })}>내 과제 목록 →</a>
      </p>
    </div>
  );
}

/** 426 — 숫자 칸. 누르면 그 상자로 옮기고 잠깐 테두리를 깜빡인다(418 과 같은 방식) */
function Kpi({ target, value, label, sub, tone = "" }: { target: string; value: ReactNode; label: string; sub: string; tone?: string }) {
  return (
    <button type="button" className={`ts-kpi link my-kpi${tone ? ` my-kpi-${tone}` : ""}`} onClick={() => goToBox(target)} title={`${label} — 눌러서 그 상자로`}>
      <b>{value}</b>
      <span>{label}</span>
      <em className="muted">{sub}</em>
    </button>
  );
}

export function goToBox(id: string): void {
  const el = document.querySelector<HTMLElement>(`[data-testid=${id}]`);
  if (!el) return;
  el.scrollIntoView({ behavior: "smooth", block: "start" });
  el.classList.remove("ts-flash");
  void el.offsetWidth;
  el.classList.add("ts-flash");
  window.setTimeout(() => el.classList.remove("ts-flash"), 1600);
}

function taskKey(task: MyTask): string {
  return `${task.from_project ?? task.project_id}-${task.entry_id ?? "o"}-${task.line}`;
}

function dueClass(days: number | null): string {
  if (days === null) return "due muted";
  if (days < 0) return "due due-danger";
  if (days <= 7) return "due due-warn";
  return "due";
}

function dueLabel(task: MyTask): string {
  if (task.days_left === null) return task.date ? `${task.date.slice(5).replace("-", "/")} 일지` : "기한 없음";
  if (task.days_left < 0) return `기한 ${-task.days_left}일 지남`;
  if (task.days_left === 0) return "오늘까지";
  const d = new Date(`${task.due}T00:00:00`);
  // 443 — 7일 안은 색(주황)만이 아니라 글자로도
  return `${task.days_left <= 7 ? "임박 " : ""}${d.getMonth() + 1}/${d.getDate()}(${WEEKDAYS[d.getDay()]})`;
}

function daysUntil(date: string): number {
  const d = new Date(`${date}T00:00:00`);
  const t = new Date();
  const today = new Date(t.getFullYear(), t.getMonth(), t.getDate());
  return Math.round((d.getTime() - today.getTime()) / 86400000);
}

/** 보고 준비에 넣는 상태 — 예정 · 보류 과제는 아직 보고할 일이 없다 */
const ACTIVE = ["in_progress", "reviewing"];

const WEEKDAYS = ["일", "월", "화", "수", "목", "금", "토"];

/** 337 — "12월 1일(화)" · 오늘이면 "오늘" */
function nextReportText(date: string): string {
  const d = new Date(`${date}T00:00:00`);
  const today = new Date();
  const same = d.getFullYear() === today.getFullYear() && d.getMonth() === today.getMonth() && d.getDate() === today.getDate();
  const text = `${d.getMonth() + 1}월 ${d.getDate()}일(${WEEKDAYS[d.getDay()]})`;
  return same ? `오늘 ${text}` : text;
}

/** 337 — 과제 줄의 보고 상태 한 마디 */
function reportStateText(report: MyWorkProject["report"]): string {
  if (report === null) return "보고 불필요";
  if (!report) return "";
  const after = report.unreported_entries > 0 ? ` · 보고 뒤 일지 ${report.unreported_entries}건` : " · 보고 뒤 일지 없음";
  if (report.never_reported) return `아직 보고 안 함${after}`;
  return `마지막 보고 ${report.days_since_report ?? "?"}일 전${after}`;
}


/** 435 — [바뀐 곳 보기] 를 누르면 그때 한 번 불러 펼친다(팀장 홈 "팀원이 고친 것" 의 반대 방향) */
function ChangeDiff({ params }: { params: Record<string, string> }) {
  const [open, setOpen] = useState(false);
  const [diff, setDiff] = useState<EditDiff | null>(null);
  const [error, setError] = useState<string | null>(null);
  return (
    <>
      <button type="button" className="link-button my-change-toggle" data-testid="my-change-diff" onClick={() => {
        setOpen((v) => !v);
        if (!diff && !error) api.myWorkDiff(params).then(setDiff).catch((err: Error) => setError(err.message));
      }}>{open ? "접기" : "바뀐 곳 보기"}</button>
      {open && (
        <div className="my-change-diff">
          {error ? <p className="error">{error}</p> : !diff ? <p className="muted loading-line" role="status">불러오는 중…</p> : (
            <>
              <p className="hint">{diffCounts(diff)}</p>
              {/* 서식을 통째로 바꾸면 앞줄이 모두 지운 줄이라 더한 줄이 잘렸다 — 펼치면 다 보이고 상자 안에서 굴린다 */}
              {diff.lines.length > 0 && <DiffLines lines={diff.lines} />}
            </>
          )}
        </div>
      )}
    </>
  );
}

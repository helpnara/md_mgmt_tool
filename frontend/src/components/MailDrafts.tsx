import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import EmptyState from "./EmptyState";
import { copyText } from "../clipboard";
import Ico from "./Ico";
import ProjectPicker, { type PickItem } from "./ProjectPicker";
import { Inbox, Mail, Paperclip, Check } from "lucide-react";
import { api } from "../api";
import { getMe, isManager } from "../me";
/** 502 — 팀원도 자기 메일 초안함(자기 담당 과제 · 검토 담당 접수에만 넣음) */
const canUseMail = () => isManager() || (getMe().role === "member" && !!getMe().name);
import { notifyError, notifyInfo } from "../notify";
import { projectLink } from "../nav";
import { renderMarkdown } from "../markdown";
import type { MailDraft, MailDraftListing, MailFetchJob, MailHitStats, MailRuleCheck, Project, StatusInfo } from "../types";
import IconTitle from "./IconTitle";
import MoreMenu from "./MoreMenu";

/**
 * 메일 초안함 (TODO 477 · 474 ①) — 받은편지함 메일을 진행일지 **초안**으로 모아 두고, 과제를 골라 저장한다.
 * 메일 1통 = 진행일지 1개. 과제는 사람이 고름(후보 1 ~ 3 과 까닭). 첨부는 기본 모두 넣기 — 빼고 싶은 것만 체크를 푼다.
 * 사람의 결정(저장 · 관련 없음 · 나중에)은 분류 기록에 남아 필터 · 매핑 규칙을 키운다.
 */
const STATUS_CHIPS: { key: string; label: string }[] = [
  { key: "", label: "할 일(새 메일 · 나중에)" },
  { key: "new", label: "새 메일" },
  { key: "later", label: "나중에" },
  { key: "saved", label: "저장됨" },
  { key: "already", label: "이미 반영" },
  { key: "ignored", label: "관련 없음" },
  { key: "all", label: "전체" },
];
const DAY_CHOICES = [7, 14, 30];
/** 490 — 접수 번호(R2026-…-001)면 접수. 넣는 곳이 접수면 검토기록, 과제면 진행일지 */
const isIntake = (id: string) => /^R\d{4}-/.test(id);
const targetLink = (id: string) => (isIntake(id) ? `#/intakes/${encodeURIComponent(id)}` : projectLink(id));

export default function MailDrafts({ query }: { query: string }) {
  const params = new URLSearchParams(query);
  const focusProject = params.get("project") ?? "";
  const [listing, setListing] = useState<MailDraftListing | null>(null);
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [days, setDays] = useState<number | null>(null);
  // 481 — 가져오기는 뒤에서 돈다. 진행을 1초마다 받아 보인다(다른 화면에 갔다 와도 이어서)
  const [job, setJob] = useState<MailFetchJob | null>(null);
  const fetching = Boolean(job?.running);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [bulkProject, setBulkProject] = useState("");
  // 511 — 방금 한꺼번에 지운 것(되돌리기용) — 지우기 전 상태별로
  const [undoable, setUndoable] = useState<{ label: string; back: Record<"new" | "later", string[]> } | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [intakes, setIntakes] = useState<PickItem[]>([]);
  const [statuses, setStatuses] = useState<StatusInfo[]>([]);
  useEffect(() => { api.meta().then((m) => setStatuses(m.statuses)).catch(() => undefined); }, []);

  const [hit, setHit] = useState<MailHitStats | null>(null);
  const load = useCallback(() => {
    api.mailDraftStats().then((s) => setHit(s.hit)).catch(() => undefined);
    api.mailDrafts({ status, q, project: focusProject })
      .then((data) => {
        setListing(data);
        setDays((now) => now ?? data.options.days_default);
        setError(null);
      })
      .catch((err: Error) => setError(err.message));
  }, [status, q, focusProject]);
  useEffect(load, [load]);
  useEffect(() => {
    api.listProjects({ year: "all" }).then(setProjects).catch(() => setProjects([]));
    // 490 — 아직 판정 전인 접수(풀)도 넣을 곳으로
    api.intakes({ scope: "pool" }).then((l) => setIntakes(l.items.map((i) => ({ id: i.id, title: i.title, status: i.status, kind: "intake" as const, statusLabel: i.status_label }))))
      .catch(() => setIntakes([]));
    if (canUseMail()) api.mailFetchStatus().then((now) => { if (now.running) setJob(now); }).catch(() => undefined);
  }, []);
  useEffect(() => {
    if (!job?.running) return;
    const timer = window.setInterval(() => {
      api.mailFetchStatus().then((now) => {
        setJob(now);
        if (!now.running) {
          if (now.error) notifyError(now.error);
          else if (now.result) {
            const r = now.result;
            notifyInfo(`${now.cancelled ? "멈췄습니다 — " : ""}새 메일 ${r.new}통을 초안함에 넣었습니다${r.already ? ` · 이미 본 메일 ${r.already}통은 건너뜀` : ""}${r.more ? " · 더 있음 — 한 번 더 누르세요" : ""}${r.errors ? ` · 읽지 못한 메일 ${r.errors}통` : ""}.`);
          }
          load();
        }
      }).catch(() => undefined);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [job?.running, load]);

  // 489 — 메일 프로그램처럼: 화면 전체는 굴러가지 않고 목록 · 초안 두 칸이 각자 굴러간다. 두 칸의 높이 = 창 높이 − 두 칸 위쪽 자리 − 바닥 여백.
  // 위 칸(도구 줄)이 펼쳐지거나 창 크기가 바뀌면 다시 잰다. 좁은 화면(한 단)은 그대로 한 줄로 흐른다(CSS).
  const layoutRef = useRef<HTMLDivElement>(null);
  const toolbarRef = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const fit = () => {
      const layout = layoutRef.current;
      if (!layout) return;
      const main = layout.closest("main");
      const bottom = main ? parseFloat(getComputedStyle(main).paddingBottom) || 0 : 0;
      const top = layout.getBoundingClientRect().top + window.scrollY;
      const height = Math.max(420, Math.floor(window.innerHeight - top - bottom - 2));
      // 508 — 같은 값이면 다시 쓰지 않는다(쓰면 또 크기가 바뀐 것으로 보아 되돌이)
      if (layout.style.getPropertyValue("--mail-pane-h") !== `${height}px`) layout.style.setProperty("--mail-pane-h", `${height}px`);
    };
    fit();
    window.addEventListener("resize", fit);
    // 508 — 크기 알림 안에서 바로 높이를 바꾸면 브라우저가 "ResizeObserver loop …" 를 낸다. 다음 그리기로 미룬다
    let frame = 0;
    const later = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(fit); };
    const watch = new ResizeObserver(later);
    if (toolbarRef.current) watch.observe(toolbarRef.current);
    return () => { window.removeEventListener("resize", fit); cancelAnimationFrame(frame); watch.disconnect(); };
  }, []);

  const targets = useMemo<PickItem[]>(() => {
    const all: PickItem[] = [...intakes, ...projects];
    if (isManager()) return all;
    const me = getMe();   // 502 — 팀원은 자기 담당 과제 · 검토 담당 접수만 고를 수 있다(서버도 같음)
    return all.filter((t) => (t.kind === "intake" ? (me.intakes ?? []).includes(t.id) : me.projects.includes(t.id)));
  }, [projects, intakes]);
  const titles = useMemo(() => new Map(targets.map((p) => [p.id, p.title])), [targets]);
  const groups = useMemo(() => {
    const out = new Map<string, MailDraftListing["items"]>();
    for (const item of listing?.items ?? []) {
      const key = item.project_id || "";
      out.set(key, [...(out.get(key) ?? []), item]);
    }
    return [...out.entries()].sort(([a], [b]) => (a === "" ? 1 : b === "" ? -1 : a.localeCompare(b)));
  }, [listing]);

  // 491 — 결정(저장 · 이미 반영 · 관련 없음 · 나중에)하면 목록의 다음 초안을 바로 연다(하나씩 검수할 때 목록을 다시 누르지 않게).
  // 보이는 순서(묶음 순서 그대로)에서 바로 아래, 없으면 바로 위. 다음이 없으면 닫는다.
  const advance = (fromId: string) => {
    const order = groups.flatMap(([, items]) => items.filter((i) => i.status === "new" || i.status === "later").map((i) => i.id));
    const at = order.indexOf(fromId);
    const next = at >= 0 ? (order[at + 1] ?? order[at - 1] ?? null) : (order[0] ?? null);
    setSelected(next && next !== fromId ? next : null);
    load();
  };

  if (!canUseMail()) return <section className="card"><p className="muted">메일 초안함은 서버 · 팀장 PC 와 명부에 등록된 팀원 PC 에서 씁니다.</p></section>;

  const fetchMail = async () => {
    try {
      setJob(await api.fetchMail(days ?? 14));
    } catch (err) {
      notifyError((err as Error).message);
    }
  };

  const assign = async () => {
    if (!bulkProject || checked.size === 0) return;
    try {
      const res = await api.assignMailDrafts([...checked], bulkProject);
      notifyInfo(`${res.assigned}건의 과제를 ${bulkProject} 로 정했습니다 — 저장은 한 건씩 확인한 뒤.`);
      setChecked(new Set());
      load();
    } catch (err) {
      notifyError((err as Error).message);
    }
  };

  // 511 — 여러 건 한 번에: 관련 없음(초안함에서 지우기) · 나중에 · 같은 보낸 사람 · 보낸 사람 막기
  const items = listing?.items ?? [];
  const canPick = (i: MailDraftListing["items"][number]) => i.status === "new" || i.status === "later" || (status === "ignored" && i.status === "ignored");
  const pickable = items.filter(canPick);
  const viewingIgnored = status === "ignored";
  const allPicked = pickable.length > 0 && pickable.every((i) => checked.has(i.id));
  const pickMany = (ids: string[], on: boolean) => setChecked((now) => {
    const next = new Set(now);
    for (const id of ids) { if (on) next.add(id); else next.delete(id); }
    return next;
  });
  const backOf = (ids: string[]) => {
    const back: Record<"new" | "later", string[]> = { new: [], later: [] };
    for (const id of ids) {
      const item = items.find((i) => i.id === id);
      if (item && (item.status === "new" || item.status === "later")) back[item.status].push(id);
    }
    return back;
  };
  const bulkDecide = async (target: "new" | "later" | "ignored") => {
    const ids = [...checked];
    if (ids.length === 0) return;
    const back = backOf(ids);
    try {
      const res = await api.decideMailDrafts(ids, target);
      const label = target === "ignored" ? `${res.changed}건을 관련 없음으로 지웠습니다` : target === "later" ? `${res.changed}건을 나중에로 미뤘습니다` : "";
      if (label) setUndoable({ label, back }); else notifyInfo(`${res.changed}건을 새 메일로 되돌렸습니다.`);
      if (selected && ids.includes(selected)) setSelected(null);
      setChecked(new Set());
      load();
    } catch (err) {
      notifyError((err as Error).message);
    }
  };
  const undoBulk = async () => {
    if (!undoable) return;
    try {
      for (const key of ["new", "later"] as const) {
        if (undoable.back[key].length) await api.decideMailDrafts(undoable.back[key], key);
      }
      notifyInfo("되돌렸습니다.");
      setUndoable(null);
      load();
    } catch (err) {
      notifyError((err as Error).message);
    }
  };
  const pickedSenders = () => [...new Set(items.filter((i) => checked.has(i.id)).map((i) => i.from.address).filter(Boolean))];
  const pickSameSender = () => {
    const senders = new Set(pickedSenders());
    pickMany(pickable.filter((i) => senders.has(i.from.address)).map((i) => i.id), true);
  };
  const muteSenders = async () => {
    const senders = pickedSenders();
    if (senders.length === 0) return;
    if (!window.confirm(`이 보낸 사람 ${senders.length}곳을 차단합니다:\n${senders.join("\n")}\n\n지금 초안함의 이 사람들 메일은 관련 없음으로 지우고, 앞으로 가져오는 메일도 바로 관련 없음 칸으로 넣습니다(메일 서버의 메일은 그대로). 계속할까요?`)) return;
    try {
      const back = backOf(pickable.filter((i) => senders.includes(i.from.address)).map((i) => i.id));
      const res = await api.muteMailSenders(senders, true);
      setUndoable({ label: `보낸 사람 ${senders.length}곳을 차단하고 ${res.ignored}건을 관련 없음으로 지웠습니다(차단 해제는 위 [차단한 보낸 사람]에서)`, back });
      if (selected && res.ids.includes(selected)) setSelected(null);
      setChecked(new Set());
      load();
    } catch (err) {
      notifyError((err as Error).message);
    }
  };
  const unmute = async (address: string) => {
    try {
      await api.muteMailSenders([address], false);
      notifyInfo(`${address} 차단을 해제했습니다 — 앞으로 오는 메일은 새 메일로 들어옵니다.`);
      load();
    } catch (err) {
      notifyError((err as Error).message);
    }
  };

  const last = listing?.last_fetch;
  return (
    <section className="mail-drafts" data-testid="mail-drafts">
      <div className="card mail-toolbar" ref={toolbarRef}>
        <IconTitle icon={Inbox}>메일 초안함</IconTitle>
        <p className="hint" title="고른 결정(저장 · 이미 반영 · 관련 없음 · 나중에)은 분류 기록에 남아 과제 후보 · 필터를 키우는 데 씁니다.">
          메일 한 통 = 진행일지 하나 — 과제를 고르고, 필요 없는 첨부는 체크를 풀어 [진행일지로 저장]하세요.
        </p>
        <div className="filters mail-filters">
          <button type="button" className="primary" disabled={fetching || !listing?.options.configured} data-testid="mail-fetch" onClick={() => void fetchMail()}
            title={listing?.options.configured ? undefined : "서버 PC 의 설정 › 시험 › 메일 서버 연결에서 먼저 설정해 주세요"}>
            {fetching ? "가져오는 중…" : "새 메일 가져오기"}
          </button>
          <label className="inline-label">기간
            <select value={DAY_CHOICES.includes(days ?? 14) ? String(days ?? 14) : "custom"} data-testid="mail-days"
              onChange={(e) => setDays(e.target.value === "custom" ? (days ?? 14) : Number(e.target.value))}>
              {DAY_CHOICES.map((n) => <option key={n} value={n}>최근 {n}일</option>)}
              <option value="custom">직접</option>
            </select>
          </label>
          {!DAY_CHOICES.includes(days ?? 14) && (
            <input type="number" min={1} max={120} className="mail-days-input" value={days ?? 14} aria-label="기간(일)"
              onChange={(e) => setDays(Math.max(1, Math.min(120, Number(e.target.value) || 1)))} />
          )}
          <input type="search" value={q} placeholder="보낸 사람 · 제목 찾기" aria-label="초안 찾기" onChange={(e) => setQ(e.target.value)} />
          <a className="button-like ghost" href="/api/mail-drafts/log.csv" data-testid="mail-log-csv">분류 기록 CSV</a>
        </div>
        <div className="edit-kinds" role="group" aria-label="상태">
          {STATUS_CHIPS.map((chip) => {
            const n = chip.key === "" ? (listing ? listing.counts.new + listing.counts.later : 0)
              : chip.key === "all" ? Object.values(listing?.counts ?? {}).reduce((a, b) => a + b, 0) : listing?.counts[chip.key as "new"] ?? 0;
            return (
              <button key={chip.key || "todo"} type="button" className={status === chip.key ? "chip on" : "chip"} aria-pressed={status === chip.key}
                onClick={() => setStatus(chip.key)}>{chip.label} {n}</button>
            );
          })}
          {focusProject && <span className="edit-kind-note">{focusProject} 의 후보만 보는 중 · <a href="#/mail">전체</a></span>}
        </div>
        <div className="mail-meta-row">
        <p className="hint" data-testid="mail-last-fetch">
          {last ? `마지막 가져오기 ${last.at.replace("T", " ").slice(0, 16)} · 최근 ${last.days}일 · 새 ${last.new}통 · 이미 본 ${last.already}통` : "아직 가져온 적이 없습니다."}
        </p>
        {job?.running && <FetchProgress job={job} onCancel={() => void api.cancelMailFetch().then(setJob)} />}
        {hit && <HitRate hit={hit} titles={titles} />}
        {(listing?.muted?.length ?? 0) > 0 && (
          <details className="mail-muted" data-testid="mail-muted">
            <summary>차단한 보낸 사람 {listing!.muted!.length}</summary>
            <p className="muted">이 주소의 메일은 가져올 때 바로 관련 없음 칸으로 들어갑니다(메일 서버의 메일은 그대로).</p>
            <ul>
              {listing!.muted!.map((m) => (
                <li key={m.address}><code>{m.address}</code> <span className="muted">{m.at.slice(0, 10)}</span>{" "}
                  <button type="button" className="link-button" data-testid="mail-unmute" onClick={() => void unmute(m.address)}>차단 해제</button></li>
              ))}
            </ul>
          </details>
        )}
        {listing && (
          <span className="hint" data-testid="mail-mode-line">
            가져오기 — {listing.options.fetch_mode === "auto"
              ? `자동 ${listing.options.interval_min < 60 ? `${listing.options.interval_min}분` : `${listing.options.interval_min / 60}시간`}${listing.options.auto ? ` · 다음 ${listing.options.auto.next_at.slice(5).replace("T", " ")}` : ""}`
              : "누를 때만"} · 기본 기간 {listing.options.days_default}일 ·{" "}
            {listing.options.auto && listing.options.auto.fails >= 3 && <b className="warn-text">자동 가져오기 {listing.options.auto.fails}번 실패 · </b>}
            <a href="#/settings?tab=link">설정 › 연동에서 바꾸기</a>
          </span>
        )}
        </div>
        {!listing?.options.configured && <p className="warn-text">메일 계정이 없습니다 — <a href="#/me">내 설정 › 내 메일 계정</a>에서 사용자 이름 · 비밀번호를 적고 [연결 시험] 해 주세요(서버 주소 · 방식은 서버 PC 관리자가 한 번).</p>}
      </div>
      {error && <p className="error">{error}</p>}
      <div className="mail-layout" ref={layoutRef} data-testid="mail-layout">
        <div className="card mail-list" data-testid="mail-list">
          {checked.size > 0 && (
            <div className="mail-bulk" data-testid="mail-bulk">
              <div className="mail-bulk-row">
                <b>선택한 {checked.size}건</b>
                <span className="grow" />
                {viewingIgnored ? (
                  <button type="button" className="ghost small" data-testid="mail-bulk-restore" onClick={() => void bulkDecide("new")}>새 메일로 되돌리기</button>
                ) : (<>
                <button type="button" className="ghost small danger" data-testid="mail-bulk-ignore" title="필요 없는 메일 — 관련 없음 칸으로 옮깁니다(분류 기록에 남고 30일 뒤 정리, 그동안 되살릴 수 있음). 메일 서버의 메일은 그대로"
                  onClick={() => void bulkDecide("ignored")}>관련 없음으로 지우기</button>
                <button type="button" className="ghost small" data-testid="mail-bulk-later" onClick={() => void bulkDecide("later")}>나중에</button>
                </>)}
                <MoreMenu small label="선택한 메일 더 보기" testId="mail-bulk-more">
                  <button type="button" className="ghost" data-testid="mail-bulk-same-sender" onClick={pickSameSender}>같은 보낸 사람 메일도 선택</button>
                  <button type="button" className="ghost" data-testid="mail-bulk-mute" onClick={() => void muteSenders()}>보낸 사람 차단(앞으로 바로 관련 없음)</button>
                  <button type="button" className="ghost" onClick={() => setChecked(new Set())}>선택 해제</button>
                </MoreMenu>
              </div>
              {!viewingIgnored && <div className="mail-bulk-row">
                <ProjectPicker projects={targets} statuses={statuses} value={bulkProject} onPick={setBulkProject} testId="mail-bulk-project" />
                <button type="button" className="primary small" disabled={!bulkProject} onClick={() => void assign()}>이 과제로 한꺼번에</button>
              </div>}
            </div>
          )}
          {undoable && checked.size === 0 && (
            <p className="hint mail-undo-line" role="status" data-testid="mail-bulk-done">
              {undoable.label} · <button type="button" className="link-button" data-testid="mail-bulk-undo" onClick={() => void undoBulk()}>되돌리기</button>
              {" "}<button type="button" className="link-button muted" aria-label="알림 닫기" onClick={() => setUndoable(null)}>닫기</button>
            </p>
          )}
          {pickable.length > 0 && (
            <label className="check-label mail-pick-all" data-testid="mail-pick-all">
              <input type="checkbox" checked={allPicked} onChange={(e) => pickMany(pickable.map((i) => i.id), e.target.checked)} />
              {allPicked ? "모두 선택됨" : `보이는 ${pickable.length}건 모두 선택`}
            </label>
          )}
          {(listing?.items.length ?? 0) === 0 && <EmptyState icon={Inbox} testId="mail-empty">초안이 없습니다{status === "" ? " — [새 메일 가져오기]를 누르세요" : ""}.</EmptyState>}
          {groups.map(([pid, items]) => (
            <div key={pid || "none"} className="mail-group">
              <h4 className="mail-group-head">
                {items.some(canPick) && (
                  <input type="checkbox" aria-label="이 묶음 모두 고르기" data-testid="mail-group-pick"
                    checked={items.filter(canPick).every((i) => checked.has(i.id))}
                    onChange={(e) => pickMany(items.filter(canPick).map((i) => i.id), e.target.checked)} />
                )}
                {pid ? <>{pid} {titles.get(pid) ?? ""}</> : "과제 미정"} <span className="muted">{items.length}</span>
              </h4>
              <ul className="mail-items">
                {items.map((item) => (
                  <li key={item.id} className={[selected === item.id ? "on" : "", `mail-${item.status}`].join(" ")} data-testid="mail-item">
                    <input type="checkbox" checked={checked.has(item.id)} disabled={item.status === "saved" || item.status === "already"} aria-label="고르기"
                      onChange={(e) => setChecked((now) => { const next = new Set(now); if (e.target.checked) next.add(item.id); else next.delete(item.id); return next; })} />
                    <button type="button" className="mail-item-open" onClick={() => setSelected(item.id)}>
                      <span className="mail-item-head">
                        <span className="muted">{item.date.slice(5, 16).replace("T", " ")}</span>
                        <b>{item.from.name || item.from.address}</b>
                        {item.status !== "new" && <span className="tag">{item.muted ? "차단한 보낸 사람" : item.status_label}</span>}
                        {item.attachments > 0 && <span className="muted"><Ico i={Paperclip} />{item.attachments}</span>}
                      </span>
                      <span className="mail-item-subject">{item.subject}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
        {selected ? (
          <DraftPanel key={selected} id={selected} titles={titles} projects={targets} statuses={statuses} focusProject={focusProject} onChanged={load} onDecided={() => advance(selected)} llm={!!listing?.llm} />
        ) : (
          <div className="card mail-detail muted">왼쪽에서 초안을 고르세요.</div>
        )}
      </div>
    </section>
  );
}

/** 484-1 — 과제 후보 맞힘률: 과제를 고른 결정(저장 · 이미 반영) 가운데 1순위 · 3개 안 · 후보 밖, 최근 틀린 예 */
function HitRate({ hit, titles }: { hit: MailHitStats; titles: Map<string, string> }) {
  const pct = (rate: number | null) => (rate === null ? "-" : `${Math.round(rate * 100)}%`);
  return (
    <details className="mail-options" data-testid="mail-hit">
      <summary>
        과제 추천 적중률 — {hit.mapped === 0 ? "아직 과제를 정한 메일이 없습니다"
          : <>1순위 <b>{pct(hit.top1_rate)}</b> · 3순위 안 {pct(hit.top3_rate)} · 추천에 없음 {pct(hit.outside_rate)} <span className="muted">({hit.mapped}건)</span></>}
      </summary>
      {hit.misses.length === 0 ? <p className="hint">빗나간 추천이 없습니다.</p> : (
        <div className="mail-miss-wrap">
          <table className="mail-miss-table">
            <thead><tr><th>메일 날짜</th><th>제목</th><th>1순위 추천 과제 · 근거</th><th>실제로 정한 과제</th></tr></thead>
            <tbody>
              {hit.misses.map((m) => (
                <tr key={`${m.at}-${m.subject}`}>
                  <td className="nowrap">{m.mail_date.slice(0, 10)}</td>
                  <td>{m.subject}<div className="muted">{m.from_address}</div></td>
                  <td>{m.top_project ? <>{m.top_project} {titles.get(m.top_project) ?? ""}<div className="muted">{m.top_reasons.join(" · ")}</div></> : <span className="muted">추천 없음</span>}</td>
                  <td>{m.chosen_project} {titles.get(m.chosen_project) ?? ""} <span className="muted">{m.chosen_rank ? `(${m.chosen_rank}순위 추천)` : "(추천에 없음)"}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="hint">과제를 정한 메일(진행일지로 저장 · 이미 반영)만 셉니다. 빗나간 추천은 최근 10건 — 추천 규칙을 고칠 자료입니다.</p>
      <RuleCheck />
    </details>
  );
}

/** 498 — 사내 LLM 요약(5줄 내외 · [더 자세히] 최대 20줄) + 확인 필요사항(최대 5개). 받은 답은 저장 전에 사람이 고친다 */
function AiSummary({ id, body, onInsert }: { id: string; body: string; onInsert: (text: string) => void }) {
  const [busy, setBusy] = useState<"" | "summary" | "detail">("");
  const [secs, setSecs] = useState(0);
  const [answer, setAnswer] = useState<{ text: string; meta: string } | null>(null);
  useEffect(() => {
    if (!busy) return;
    setSecs(0);
    const timer = window.setInterval(() => setSecs((n) => n + 1), 1000);
    return () => window.clearInterval(timer);
  }, [busy]);
  const ask = async (detail: boolean) => {
    setBusy(detail ? "detail" : "summary");
    try {
      const res = await api.mailAiSummary(id, detail, body);   // 509 — 화면에서 고친 초안 그대로(저장 전이라도)
      setAnswer({ text: res.text, meta: `${res.model ?? ""} · ${((res.elapsed_ms ?? 0) / 1000).toFixed(1)}초${res.usage?.total_tokens ? ` · 토큰 ${res.usage.total_tokens}` : ""}` });
    } catch (err) {
      notifyError((err as Error).message);
    } finally {
      setBusy("");
    }
  };
  return (
    <div className="mail-ai" data-testid="mail-ai">
      <div className="form-actions">
        <span className="mail-label">사내 LLM</span>
        <button type="button" className="ghost report" disabled={!!busy} data-testid="mail-ai-summary" onClick={() => void ask(false)}>
          {busy === "summary" ? `요약 중… ${secs}초` : "사내 LLM 요약"}
        </button>
        <button type="button" className="ghost" disabled={!!busy} data-testid="mail-ai-detail" onClick={() => void ask(true)}>
          {busy === "detail" ? `정리 중… ${secs}초` : "더 자세히(최대 20줄)"}
        </button>
        <span className="hint">요약 + 확인 필요사항(팀장 · 경영진 질문, 최대 5개). <b>아래 초안에 지금 적힌 글</b>을 보냅니다(고친 것 포함) · 첨부 · 그림은 이름만 · 답은 저장하지 않습니다.</span>
      </div>
      {answer && (
        <div className="mail-ai-answer">
          <textarea readOnly rows={Math.min(22, answer.text.split("\n").length + 1)} value={answer.text} data-testid="mail-ai-text" />
          <div className="form-actions">
            <span className="muted">{answer.meta}</span>
            <button type="button" className="ghost" onClick={async () => notifyInfo(await copyText(answer.text) ? "답을 복사했습니다." : "복사하지 못했습니다.")}>복사</button>
            <button type="button" className="primary" data-testid="mail-ai-insert" onClick={() => { onInsert(answer.text); notifyInfo("초안 맨 위에 넣었습니다 — 고친 뒤 저장하세요."); }}>초안에 넣기</button>
          </div>
        </div>
      )}
    </div>
  );
}

/** 499 — 후보 규칙 점검: 분류 기록을 반출하지 않고 앱 안에서 — 까닭별 맞힘률 · 헷갈리는 짝 · 관련 없음 유형 · 규칙 후보 다시 매기기 */
function RuleCheck() {
  const [data, setData] = useState<MailRuleCheck | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.mailRuleCheck().then(setData).catch(() => setData(null)); }, []);
  const pct = (rate: number | null) => (rate === null ? "-" : `${Math.round(rate * 100)}%`);
  if (!data) return null;
  const apply = async (key: string) => {
    setBusy(true);
    try { setData(await api.applyMailRule(key)); notifyInfo(key === "default" ? "기본 규칙으로 되돌렸습니다." : "이 규칙으로 추천합니다 — 다음 가져오기부터."); }
    catch (err) { notifyError((err as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="rule-check" data-testid="mail-rule-check">
      <h4>추천 규칙 점검 <span className="muted">— 분류 기록 {data.decisions}건(과제를 정한 것 {data.mapped} · 관련 없음 {data.ignored}) · 기록은 이 PC 밖으로 나가지 않습니다</span></h4>
      <div className="rule-check-grid">
        <div>
          <b>원인별 적중률</b> <span className="muted">— 1순위 추천의 근거가 이것이었을 때 맞은 비율</span>
          <table className="grid rule-table"><tbody>
            {data.by_reason.map((r) => <tr key={r.kind}><td>{r.label}</td><td className="num">{r.hit}/{r.seen}</td><td className="num"><b>{pct(r.rate)}</b></td></tr>)}
            {data.by_reason.length === 0 && <tr><td className="muted">아직 기록이 없습니다.</td></tr>}
          </tbody></table>
        </div>
        <div>
          <b>자주 빗나간 추천</b> <span className="muted">— 추천 과제 → 실제로 정한 과제</span>
          <table className="grid rule-table"><tbody>
            {data.confusions.map((c) => <tr key={`${c.suggested}-${c.chosen}`}><td>{c.suggested} → {c.chosen}</td><td className="num">{c.count}번</td></tr>)}
            {data.confusions.length === 0 && <tr><td className="muted">없음</td></tr>}
          </tbody></table>
          <b>관련 없음 유형</b>
          <p className="hint">{data.ignored_types.filter((t) => t.count).map((t) => `${t.label} ${t.count}`).join(" · ") || "-"}
            {data.ignored_domains.length > 0 && <> · 보낸 곳 {data.ignored_domains.map((d) => `${d.domain} ${d.count}`).join(" · ")}</>}</p>
        </div>
      </div>
      <b>추천 규칙 비교</b>
      <p className="hint rule-how" data-testid="mail-rule-how">
        지금까지 정한 메일에 규칙을 하나씩 다시 적용해 보면 1순위 적중률이 얼마였을지 보여 줍니다(메일 · 초안은 바뀌지 않습니다).
        ① 맨 위 "지금 규칙"보다 적중률이 <b>높은 줄</b>을 찾고 → ② [이 규칙 적용]을 누르면 → ③ <b>다음 가져오기부터</b> 그 규칙으로 추천합니다.
        기록이 30건쯤 쌓인 뒤에 보는 것이 좋고, 차이가 몇 %p 안 되면 그대로 두세요. "추천 없음"은 점수가 낮아 추천을 내지 않은 건수(괄호는 그중 원래 빗나갔던 것)입니다.
      </p>
      <table className="grid rule-table" data-testid="mail-rule-variants"><tbody>
        {data.variants.map((v) => (
          <tr key={v.key} className={v.applied && v.key !== "current" ? "on" : ""}>
            <td>{v.label}{v.key === "current" && <span className="muted"> ({data.rule.variant === "default" ? "기본 규칙" : "적용한 규칙"})</span>}</td>
            <td className="num"><b>{pct(v.top1_rate)}</b> <span className="muted">{v.top1}/{v.mapped}</span></td>
            <td className="num muted">추천 없음 {v.none}{v.none ? ` (원래 빗나간 것 ${v.none_was_wrong})` : ""}</td>
            <td>{v.key !== "current" && <button type="button" className="ghost small" disabled={busy || data.rule.variant === v.key} data-testid={`mail-rule-apply-${v.key}`} onClick={() => void apply(v.key)}>
              {data.rule.variant === v.key ? "적용 중" : "이 규칙 적용"}</button>}</td>
          </tr>
        ))}
      </tbody></table>
      {data.rule.variant !== "default" && <button type="button" className="link-button" disabled={busy} onClick={() => void apply("default")}>기본 규칙으로 되돌리기</button>}
    </div>
  );
}

function DraftPanel({ id, titles, projects, statuses, focusProject, onChanged, onDecided, llm }: { id: string; titles: Map<string, string>; projects: PickItem[]; statuses: StatusInfo[]; onDecided: () => void; focusProject: string; onChanged: () => void; llm: boolean }) {
  const [draft, setDraft] = useState<MailDraft | null>(null);
  const [form, setForm] = useState({ title: "", body: "", project_id: "", include: new Set<string>() });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);   // 509 — 초안은 먼저 메일 모양대로(표 · 그림) 보이고, [고치기]로 글을 고친다

  const fill = useCallback((data: MailDraft) => {
    setDraft(data);
    setForm({ title: data.title, body: data.body, project_id: data.project_id || focusProject,
      include: new Set(data.attachments.filter((a) => a.include).map((a) => a.name)) });
  }, [focusProject]);
  useEffect(() => {
    setEditing(false);
    api.mailDraft(id).then(fill).catch((err: Error) => setError(err.message));
  }, [id, fill]);

  if (error) return <div className="card mail-detail"><p className="error">{error}</p></div>;
  if (!draft) return <div className="card mail-detail"><p className="muted loading-line" role="status">불러오는 중…</p></div>;
  const done = draft.status === "saved";

  const save = async () => {
    if (!form.project_id) { notifyError("저장할 과제를 골라 주세요."); return; }
    setBusy(true);
    try {
      const res = await api.saveMailDraft(id, { project_id: form.project_id, title: form.title, body: form.body, include: [...form.include] });
      notifyInfo(`${`${res.project_id} ${titles.get(res.project_id) ?? ""}`.trim()} 에 ${isIntake(res.project_id) ? "검토기록" : "진행일지"}으로 저장했습니다${res.attachments ? ` · 첨부 ${res.attachments}개` : ""}.`);
      setDraft({ ...draft, status: "saved", status_label: "저장됨", entry_id: res.entry_id, project_id: res.project_id });
      onDecided();
    } catch (err) {
      notifyError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const already = async () => {
    if (!form.project_id) { notifyError("반영한 과제를 골라 주세요."); return; }
    setBusy(true);
    try {
      setDraft(await api.alreadyMailDraft(id, form.project_id));
      notifyInfo(`${`${form.project_id} ${titles.get(form.project_id) ?? ""}`.trim()} 에 이미 반영된 메일로 넘겼습니다 — 정한 과제로 기록했습니다.`);
      onDecided();
    } catch (err) {
      notifyError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const undo = async () => {
    setBusy(true);
    try {
      const back = await api.undoMailDraft(id);
      setDraft(back);
      setForm((now) => ({ ...now, project_id: "" }));
      notifyInfo("되돌렸습니다 — 바른 과제를 골라 다시 정해 주세요.");
      onChanged();
    } catch (err) {
      notifyError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const decide = async (status: "new" | "later" | "ignored") => {
    setBusy(true);
    try {
      setDraft(await api.decideMailDraft(id, status));
      if (status === "new") onChanged(); else onDecided();
    } catch (err) {
      notifyError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const people = (list: MailDraft["to"]) => list.map((p) => p.name || p.address).join(", ");
  const fileUrl = (name: string) => `/api/mail-drafts/${id}/files/${encodeURIComponent(name)}`;
  const reread = async () => {
    if (!window.confirm("메일 서버에서 이 메일을 다시 읽어 표 · 그림 · 전달 내용을 살립니다.\n지금 초안에 고쳐 둔 제목 · 본문은 새로 만든 것으로 바뀝니다(고른 과제는 그대로). 계속할까요?")) return;
    setBusy(true);
    try {
      fill(await api.rereadMailDraft(id));
      notifyInfo("다시 읽었습니다 — 표 · 그림 · 전달 내용을 살린 초안입니다.");
    } catch (err) {
      notifyError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const open = draft.status === "new" || draft.status === "later";

  return (
    <div className="card mail-detail" data-testid="mail-detail">
      <IconTitle icon={Mail}>{draft.subject}</IconTitle>
      <p className="hint">
        {draft.date.replace("T", " ")} · 보낸 사람 <b>{draft.from.name}</b> &lt;{draft.from.address}&gt;
        {draft.to.length > 0 && <> · 받는 사람 {people(draft.to)}</>}{draft.cc.length > 0 && <> · 참조 {people(draft.cc)}</>}
        {" "}· <span className="tag">{draft.status_label}</span>
      </p>
      <details className="mail-original">
        <summary>원문 보기{draft.cut.quote || draft.cut.signature ? " (회신 인용 · 서명을 뺀 초안입니다)" : draft.cut.forward ? " (전달 메일 — 전달된 내용까지 초안에 넣었습니다)" : ""}</summary>
        {draft.format === 2
          ? <div className="markdown mail-rendered" data-testid="mail-original-view" dangerouslySetInnerHTML={{ __html: renderMarkdown(draft.original) }} />
          : <pre>{draft.original}</pre>}
      </details>
      {draft.source && <SourceLine source={draft.source} />}
      {open && (draft.format ?? 0) < 3 && (
        <p className="hint mail-old-format" data-testid="mail-old-format">
          {draft.format === 2 ? "지난 판(v172)으로 가져온 초안입니다 — 표가 한 칸씩 늘어지거나 그림이 빠졌으면 다시 읽으세요." : "예전 방식(글자만)으로 가져온 초안입니다 — 표가 늘어지고 그림 · 전달 내용이 빠져 있을 수 있습니다."}{" "}
          <button type="button" className="link-button" disabled={busy} data-testid="mail-reread" onClick={() => void reread()}>메일 서버에서 다시 읽기</button>
        </p>
      )}
      {done ? (
        <p className="hint llm-ok" data-testid="mail-saved">
          <Ico i={Check} />{draft.project_id} {titles.get(draft.project_id) ?? ""} 의 {isIntake(draft.project_id) ? "검토기록" : "진행일지"}으로 저장했습니다 —{" "}
          <a href={isIntake(draft.project_id) ? targetLink(draft.project_id) : projectLink(draft.project_id, draft.entry_id ? { entry: String(draft.entry_id) } : {})}>열어 보기</a>
        </p>
      ) : draft.status === "already" ? (
        <p className="hint llm-ok" data-testid="mail-already-done">
          <Ico i={Check} />{draft.project_id} {titles.get(draft.project_id) ?? ""} 의 진행일지에 이미 반영된 메일로 넘겼습니다(정한 과제로 기록) —{" "}
          <a href={targetLink(draft.project_id)}>{isIntake(draft.project_id) ? "접수 열기" : "과제 열기"}</a>
          {" · "}<button type="button" className="link-button" data-testid="mail-undo" disabled={busy}
            title="잘못된 과제로 넘겼으면 — 새 메일로 되돌려 맞는 과제를 고릅니다(진행일지는 만들지 않았으므로 지울 것 없음)"
            onClick={() => void undo()}>되돌리기</button>
        </p>
      ) : draft.status === "ignored" ? null : (
        <>
          <div className="mail-projects" data-testid="mail-candidates">
            <span className="mail-label">과제</span>
            {draft.candidates.map((c, index) => (
              <label key={c.project_id} className="check-label mail-candidate">
                <input type="radio" name={`project-${id}`} checked={form.project_id === c.project_id} onChange={() => setForm({ ...form, project_id: c.project_id })} />
                <span><b>{c.project_id}</b> {c.kind === "intake" && <span className="tag intake-tag">접수</span>} {c.title} <span className="muted">— {index === 0 ? "가장 유력 · " : ""}{c.reasons.join(" · ")}</span></span>
              </label>
            ))}
            {draft.candidates.length === 0 && <span className="muted">추천할 과제를 찾지 못했습니다 — 아래에서 고르세요.</span>}
            <div className="inline-label mail-other-project">다른 과제
              <ProjectPicker projects={projects} statuses={statuses} value={draft.candidates.some((c) => c.project_id === form.project_id) ? "" : form.project_id}
                testId="mail-project-input" onPick={(pid) => setForm({ ...form, project_id: pid })} />
            </div>
          </div>
          <label className="mail-field">제목
            <input value={form.title} maxLength={100} data-testid="mail-title" onChange={(e) => setForm({ ...form, title: e.target.value })} />
          </label>
          {llm && <AiSummary id={id} body={form.body} onInsert={(text) => setForm((now) => ({ ...now, body: `${text.trim()}\n\n${now.body}` }))} />}
          <div className="mail-field">
            <div className="mail-body-head">
              <span>진행일지 초안 <span className="muted">(날짜 = 메일 날짜 {draft.date.slice(0, 10)} · 작성자 = 저장한 사람)</span></span>
              <span className="grow" />
              <button type="button" className={editing ? "chip" : "chip on"} aria-pressed={!editing} data-testid="mail-body-view" onClick={() => setEditing(false)}>보기</button>
              <button type="button" className={editing ? "chip on" : "chip"} aria-pressed={editing} data-testid="mail-body-edit" onClick={() => setEditing(true)}>고치기</button>
            </div>
            {editing
              ? <textarea rows={16} value={form.body} aria-label="진행일지 초안" data-testid="mail-body" onChange={(e) => setForm({ ...form, body: e.target.value })} />
              : <div className="markdown mail-rendered" data-testid="mail-body-preview" title="두 번 누르면 고칩니다" onDoubleClick={() => setEditing(true)}
                  dangerouslySetInnerHTML={{ __html: renderMarkdown(form.body) }} />}
          </div>
          {draft.attachments.length > 0 && (
            <div className="mail-attachments" data-testid="mail-attachments">
              <span className="mail-label">첨부 — 빼고 싶은 것만 체크를 푸세요</span>
              {draft.attachments.map((a) => {
                // 509 — 본문에 자리가 있는 그림은 본문과 함께 저장된다(빼려면 [고치기]에서 그 그림 줄을 지운다)
                const placed = form.body.includes(`/api/mail-drafts/${id}/files/${encodeURIComponent(a.name).replace(/[!'()*]/g, (c) => `%${c.charCodeAt(0).toString(16).toUpperCase()}`)}`)
                  || form.body.includes(fileUrl(a.name));
                return (
                  <label key={a.name} className="check-label">
                    <input type="checkbox" checked={placed || form.include.has(a.name)} disabled={placed}
                      onChange={(e) => setForm((now) => { const next = new Set(now.include); if (e.target.checked) next.add(a.name); else next.delete(a.name); return { ...now, include: next }; })} />
                    <a href={fileUrl(a.name)}>{a.name}</a>
                    <span className="muted">{Math.max(1, Math.round(a.size / 1024)).toLocaleString()}KB{placed ? " · 본문에 들어 있음(함께 저장)" : a.inline ? " · 본문 속 그림" : ""}</span>
                  </label>
                );
              })}
            </div>
          )}
          <div className="form-actions">
            <button type="button" className="ghost" disabled={busy} data-testid="mail-ignore" onClick={() => void decide("ignored")}>관련 없음</button>
            {draft.status === "later"
              ? <button type="button" className="ghost" disabled={busy} onClick={() => void decide("new")}>새 메일로 되돌리기</button>
              : <button type="button" className="ghost" disabled={busy} data-testid="mail-later" onClick={() => void decide("later")}>나중에</button>}
            <button type="button" className="ghost" disabled={busy || !form.project_id} data-testid="mail-already"
              title="이 메일은 이미 고른 과제의 진행일지에 넣었습니다 — 일지는 만들지 않고 넘깁니다" onClick={() => void already()}>이미 진행일지 반영 완료</button>
            <button type="button" className="primary" disabled={busy || !form.project_id} data-testid="mail-save" onClick={() => void save()}>
              {busy ? "저장 중…" : isIntake(form.project_id) ? "검토기록으로 저장" : "진행일지로 저장"}
            </button>
          </div>
        </>
      )}
      {draft.status === "ignored" && (
        <p className="hint">관련 없음으로 넘긴 메일입니다. <button type="button" className="link-button" onClick={() => void decide("new")}>새 메일로 되돌리기</button></p>
      )}
    </div>
  );
}

/** 510 — 본문을 어떻게 읽었는지(내용 없이 구조만). 표가 늘어지거나 그림이 빠지면 이 줄을 알려 주면 까닭을 찾는다 */
function SourceLine({ source }: { source: NonNullable<MailDraft["source"]> }) {
  const how = source.part === "html" ? "HTML 본문 → 표 · 그림 살림"
    : source.part === "plain" ? "글자 본문(메일에 HTML 이 없음)"
    : source.part.startsWith("html-text") ? `HTML 을 옮기지 못해 글자만(${source.error || "오류"})`
    : source.part === "html+plain" ? "HTML 이 비어 글자 본문으로" : "본문 없음";
  const bad = source.part !== "html";
  const missing = source.cid_refs > 0 && source.images < source.cid_refs;
  return (
    <details className={`mail-source${bad || missing ? " warn" : ""}`} data-testid="mail-source">
      <summary>본문 읽기: {how} · 표 {source.tables} · 그림 {source.images}/{source.cid_refs}{missing ? " (작은 그림 · 못 찾은 그림은 뺌)" : ""}</summary>
      <p className="muted">메일 짜임: <code>{source.mime || "?"}</code>{source.charset ? ` · 글자 코드 ${source.charset}` : ""} · HTML {source.html_kb}KB</p>
      <p className="muted">표가 한 칸씩 늘어지거나 그림이 빠졌으면 이 줄을 알려 주세요(메일 내용은 들어 있지 않습니다).</p>
    </details>
  );
}

/** 481 — 가져오기 진행: 단계 · 받은편지함 메일 수 · 훑은 수 · 새 메일 · 받은 수 · 만든 초안 · 걸린 시간 · [멈추기] */
function FetchProgress({ job, onCancel }: { job: MailFetchJob; onCancel: () => void }) {
  const making = job.stage === "초안 만드는 중";
  const value = making ? job.made ?? 0 : job.scanned ?? 0;
  const max = making ? Math.max(1, job.found ?? 0) : job.total ? Math.max(1, job.total) : 0;
  return (
    <div className="mail-progress" role="status" data-testid="mail-progress">
      <div className="mail-progress-line">
        <b className="loading-line">{job.stage ?? "준비 중"}</b>
        <span className="muted">
          {job.total != null && ` · 받은편지함 ${job.total.toLocaleString()}통`}
          {` · 확인 ${(job.scanned ?? 0).toLocaleString()}`}
          {` · 새 메일 ${(job.found ?? 0).toLocaleString()}`}{job.fetched ? ` (받음 ${job.fetched})` : ""}
          {job.made ? ` · 초안 ${job.made}/${job.found}` : ""}
          {job.already ? ` · 이미 가져온 ${job.already}` : ""}
          {` · ${Math.round(job.elapsed_s ?? 0)}초`}
        </span>
        <span className="grow" />
        <button type="button" className="ghost small" disabled={job.cancel} onClick={onCancel} data-testid="mail-fetch-cancel">
          {job.cancel ? "멈추는 중…" : "멈추기"}
        </button>
      </div>
      {max > 0 ? <progress value={Math.min(value, max)} max={max} /> : <progress />}
      <p className="hint">기간({job.days}일) 밖의 메일이 이어지면 거기서 멈춥니다. 멈춰도 그때까지 받은 메일은 초안으로 넣습니다.</p>
    </div>
  );
}

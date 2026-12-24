import { useCallback, useEffect, useMemo, useState } from "react";
import EmptyState from "./EmptyState";
import { Star } from "lucide-react";
import Ico from "./Ico";
import IntakeStatsCard from "./IntakeStatsCard";
import { api } from "../api";
import { isReadonly } from "../readonly";
import LoadError from "./LoadError";
import { attempt, notifyError } from "../notify";
import { storageGet, storageSet, useScrollMemory } from "../storage";
import { uploadAttachment } from "../upload";
import { backTarget, screenLink, useAddressBar } from "../nav";
import type { Intake, IntakeListing, Meta } from "../types";
import { cellCount, cellEffect, DASH, sinceText, sumBy, useLatest } from "../util";
import TotalRow from "./TotalRow";
import IntakeForm from "./IntakeForm";
import SortHeader, { type SortState } from "./SortHeader";
import LeftTag from "./LeftTag";
import { splitPeople } from "../people";
import { getMe, isManager } from "../me";
import { isDeparted } from "../inputRules";

/**
 * 과제 접수 풀 (TODO 136).
 *
 * **풀은 줄 세운 대기열이 아니라 골라 쓰는 못이다.** 아직 판정이 안 났거나 보류된 접수를
 * 담아 두고, 요청부서·중요도·체류일로 걸러 보다가 연초·분기에 골라 착수시킨다.
 * 기본 정렬이 *오래 기다린 순* 인 것은, 요청자에게 가장 나쁜 것이 **답이 없는 것**이기 때문이다.
 *
 * 과제 목록과 **섞지 않는다.** 접수는 과제가 아니다 — 착수가 정해지면 승격해서 과제가 된다.
 */
interface Props {
  meta: Meta;
  query: string;
  /** 명부에 사람을 넣으면 메타를 다시 읽게 (TODO 214 D6) */
  onMetaChange?: () => void;
}

const DEFAULTS = {
  scope: "pool",
  status: "",
  nature: "",
  category: "",
  priority: "",
  team: "",
  year: "",
  picked: "",
  stale: "",
  decided_year: "",
  q: "",
  // 468 — 검토 담당(이름) · none = 아무도 안 맡은 것
  reviewer: "",
  sort: "age",
  // 열 머리를 누르면 방향도 정한다 — 비우면 그 정렬의 기본 방향 (TODO 154, 과제목록과 같은 방식)
  order: "",
  back: "",
};
type Filters = typeof DEFAULTS;

function readFilters(params: URLSearchParams): Filters {
  const out = { ...DEFAULTS };
  for (const key of Object.keys(out) as (keyof Filters)[]) out[key] = params.get(key) ?? DEFAULTS[key];
  return out;
}

export default function IntakePool({ meta, query, onMetaChange }: Props) {
  // 465 — 팀원 PC: 내가 검토 담당인 접수를 표시하고, [내가 검토할 접수만] 으로 좁힌다(기본 꺼짐 — 공유가 먼저, 454 와 같음)
  const myIntakes = getMe().role === "member" ? getMe().intakes ?? [] : [];
  const [reviewOnly, setReviewOnly] = useState(false);
  // 468 — 검토 담당 고르기의 이름: 명부의 떠나지 않은 사람
  const reviewerNames = useMemo(
    () => meta.people.filter((name) => !(meta.people_left ?? []).some((p) => p.name === name && isDeparted(p))),
    [meta.people, meta.people_left],
  );
  const [filters, setFilters] = useState<Filters>(() => readFilters(new URLSearchParams(query)));
  const [data, setData] = useState<IntakeListing | null>(null);
  // 468 · 469 — 접수 번호 칸은 **가장 긴 번호에 맞춘 폭**. 팀 코드가 붙으면(R2026-소재-001) 번호가 길어져, 112px 로
  // 못 박았더니 번호가 과제명 칸으로 넘쳐 글자가 겹쳤다. 실제 글꼴로 재서 정한다(좌우 여백 14 + 14, 여유 6)
  const idWidth = useMemo(() => {
    const ids = data?.items.map((item) => item.id) ?? [];
    if (ids.length === 0) return 0;
    try {
      // 화면과 같은 글꼴 · 크기 · 굵기로 DOM 에서 잰다(캔버스는 한글 대체 글꼴 폭이 달라 짧게 나왔다)
      const probe = document.createElement("span");
      probe.className = "intake-id-probe";
      document.body.appendChild(probe);
      let widest = 0;
      for (const id of ids) {
        probe.textContent = id;
        widest = Math.max(widest, probe.getBoundingClientRect().width);
      }
      probe.remove();
      return Math.min(220, Math.max(112, Math.ceil(widest) + 32));   // 좌우 여백 14 + 14, 여유 4 · 아주 긴 팀 코드는 220px 에서 하이픈 자리 줄바꿈
    } catch {
      return 0;
    }
  }, [data]);
  const [error, setError] = useState<string | null>(null);
  const [showStats, setShowStats] = useState(false);
  const [creating, setCreating] = useState(() => new URLSearchParams(query).get("new") === "1");
  const [term, setTerm] = useState(filters.q);
  // 503 U1 — 덜 쓰는 거르기는 [더 거르기 ▾] 안에(펼침 기억 · 접혀도 걸린 조건 수)
  const [moreOpen, setMoreOpen] = useState(() => storageGet("md-mgmt:intake-more") === "1");
  const moreActive = (["status", "nature", "category", "priority", "team", "year", "reviewer"] as const)
    .filter((key) => (filters as unknown as Record<string, string>)[key]).length;

  // 조건 · 찾기를 빨리 바꾸면 앞 요청이 늦게 올 수 있다 — 마지막 것만 (TODO 210 ①)
  const latest = useLatest();
  const load = useCallback(() => {
    const mine = latest();
    const { back: _back, ...rest } = filters;
    api
      .intakes(rest)
      .then((result) => {
        if (!mine()) return;
        setData(result);
        setError(null);
      })
      .catch((err: Error) => mine() && setError(err.message));
  }, [filters, latest]);
  useEffect(load, [load]);
  // 접수를 열었다 돌아오면 보던 자리로 (TODO 210 ③)
  useScrollMemory(data !== null);

  useAddressBar(
    "intakes",
    Object.fromEntries(
      Object.entries(filters).filter(([key, value]) => value !== DEFAULTS[key as keyof Filters]),
    ) as Record<string, string>,
    (params) => setFilters(readFilters(params)),
  );

  const set = (patch: Partial<Filters>) => setFilters((prev) => ({ ...prev, ...patch }));
  const statusLabel = (key: string) => meta.intake_statuses.find((s) => s.key === key)?.label ?? key;
  const summary = data?.summary;
  const narrowed = Object.entries(filters).some(
    ([key, value]) => !["sort", "order", "back", "scope"].includes(key) && value !== DEFAULTS[key as keyof Filters],
  );

  async function togglePicked(item: Intake) {
    // 동작 실패는 알림으로 — 불러오기 실패 판에 섞으면 "목록을 못 불러왔다" 로 읽힌다 (TODO 161)
    if (await attempt(() => api.updateIntake(item.id, { picked: !item.picked }))) load();
  }

  // 열 머리 정렬 — 과제목록과 같은 부품(SortHeader). 방향을 비워 두면 그 정렬의 기본 방향이다.
  const BASE_ORDER: Record<string, "asc" | "desc"> = {
    age: "asc", received: "desc", priority: "asc", id: "asc", title: "asc", status: "asc", effect: "desc", decided: "desc",
    precheck: "desc",
  };
  const current: SortState = {
    key: filters.sort,
    order: (filters.order as "asc" | "desc") || BASE_ORDER[filters.sort] || "asc",
  };
  const header = (key: string, first: "asc" | "desc" = "asc") => ({
    sortKey: key,
    current,
    first,
    onSort: (next: SortState) => set({ sort: next.key, order: next.order === BASE_ORDER[next.key] ? "" : next.order }),
  });

  return (
    <section className="intake-pool">
      {filters.back && (
        <a className="back" href={backTarget(filters.back).href}>
          ← {backTarget(filters.back).label}
        </a>
      )}
      <div className="page-head with-action">
        <div>
          <h1>과제접수</h1>
          <p className="hint page-desc">
            현업 요청을 받아 검토하고, 착수가 정해지면 <b>과제로 승격</b>합니다. 과제 번호는 승격할 때 붙습니다.
          </p>
        </div>
        <div className="form-actions" style={{ margin: 0 }}>
          {/* 361 — 접수 통계 */}
          <button className={showStats ? "ghost on" : "ghost"} data-testid="intake-stats-toggle" onClick={() => setShowStats((v) => !v)}>
            통계
          </button>
          {!creating && (
            <button onClick={() => setCreating(true)} className="intake-new">
              접수 등록
            </button>
          )}
        </div>
      </div>
      {showStats && <IntakeStatsCard onClose={() => setShowStats(false)} />}

      {creating && (
        <div className="card">
          <h2>새 접수</h2>
          <IntakeForm
            meta={meta}
            onMetaChange={onMetaChange}
            submitLabel="접수 등록"
            onCancel={() => setCreating(false)}
            onSubmit={async (payload, files) => {
              const made = await api.createIntake(payload);
              // 고른 파일은 등록 직후 차례로 올린다. 하나가 실패해도 접수는 이미 있으니 상세로 가서
              // 거기서 다시 올리면 된다 — 무엇이 안 올라갔는지만 알린다 (TODO 138).
              const failed: string[] = [];
              for (const file of files) {
                try {
                  await uploadAttachment(`/api/intakes/${encodeURIComponent(made.id)}/attachments`, file, () => undefined)
                    .promise;
                } catch (err) {
                  failed.push(`${file.name} — ${(err as Error).message}`);
                }
              }
              // 막는 창(window.alert) 대신 아래 알림으로 — 상세로 넘어간 뒤에도 남아 있다 (TODO 209 ③)
              if (failed.length > 0)
                notifyError(`접수는 등록했지만 첨부 ${failed.length}건을 올리지 못했습니다 — 상세에서 다시 올려 주세요: ${failed.join(" · ")}`);
              setCreating(false);
              window.location.hash = screenLink(`intakes/${made.id}`);
            }}
          />
        </div>
      )}

      {summary && (
        <div className="card intake-summary">
          <div className="intake-summary-row">
            <button
              className={`stat-chip ${filters.scope === "pool" && !filters.status && !filters.stale ? "on" : ""}`}
              onClick={() => set({ scope: "pool", status: "", stale: "", decided_year: "" })}
            >
              풀 <b>{summary.pool}</b>
            </button>
            {meta.intake_statuses
              .filter((s) => s.pool)
              .map((s) => (
                <button
                  key={s.key}
                  className={`stat-chip ${filters.status === s.key ? "on" : ""}`}
                  onClick={() => set({ status: filters.status === s.key ? "" : s.key, stale: "", decided_year: "" })}
                >
                  {s.label} <b>{summary.counts[s.key] ?? 0}</b>
                </button>
              ))}
            <button
              className={`stat-chip warn ${filters.stale ? "on" : ""} ${summary.stale ? "" : "quiet"}`}
              onClick={() => set({ stale: filters.stale ? "" : "1", status: "", scope: "pool", decided_year: "" })}
              title={`접수 후 ${summary.stale_days}일이 지나도 판정이 없는 것 — 보류는 세지 않습니다`}
            >
              묵힘 <b>{summary.stale}</b>
              <span className="muted"> ({summary.stale_days}일↑)</span>
            </button>
          </div>
          <div className="intake-summary-row muted">
            <span>{summary.year}년 판정 —</span>
            {(["started", "rejected", "transferred", "merged"] as const).map((key) => (
              <button
                key={key}
                className={`linkish ${filters.status === key && filters.decided_year === summary.year ? "on" : ""}`}
                onClick={() => set({ scope: "closed", status: key, decided_year: summary.year, stale: "" })}
              >
                {statusLabel(key)} {summary.decided[key] ?? 0}
              </button>
            ))}
            <span>· 올해 접수 {summary.received_this_year}</span>
          </div>
        </div>
      )}

      <div className="toolbar">
        <div className="filters">
          <select value={filters.scope} onChange={(e) => set({ scope: e.target.value, status: "", decided_year: "" })} aria-label="범위">
            <option value="pool">풀 (판정 전 · 보류)</option>
            <option value="closed">판정이 난 것</option>
            <option value="all">전체</option>
          </select>
          {moreOpen && (<>
          <select value={filters.status} onChange={(e) => set({ status: e.target.value })} aria-label="상태">
            <option value="">상태 전체</option>
            {meta.intake_statuses.map((s) => (
              <option key={s.key} value={s.key}>
                {s.label}
              </option>
            ))}
          </select>
          {meta.classifications
            .filter((info) => info.key === "nature" || info.key === "category")
            .map((info) => (
              <select
                key={info.key}
                value={filters[info.key as "nature" | "category"]}
                onChange={(e) => set({ [info.key]: e.target.value } as Partial<Filters>)}
                aria-label={info.label}
              >
                <option value="">{info.label} 전체</option>
                {info.items.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
                {/* 275 — 접수에 적혀 있는데 목록에 없는 옛 값도 고를 수 있게 */}
                {(data?.unlisted?.[info.key] ?? []).map((item) => (
                  <option key={`u-${item}`} value={item}>
                    {item} (목록에 없음)
                  </option>
                ))}
                <option value="none">미지정</option>
              </select>
            ))}
          <select value={filters.priority} onChange={(e) => set({ priority: e.target.value })} aria-label="중요도">
            <option value="">중요도 전체</option>
            <option value="상">상</option>
            <option value="중">중</option>
            <option value="하">하</option>
            <option value="none">정하지 않음</option>
          </select>
          {(data?.teams.length ?? 0) > 0 && (
            <select value={filters.team} onChange={(e) => set({ team: e.target.value })} aria-label="소속">
              <option value="">소속 전체</option>
              {data!.teams.map((team) => (
                <option key={team} value={team}>
                  {team}
                </option>
              ))}
            </select>
          )}
          {(data?.years.length ?? 0) > 0 && (
            <select value={filters.year} onChange={(e) => set({ year: e.target.value })} aria-label="접수 연도">
              <option value="">접수 연도 전체</option>
              {data!.years.map((year) => (
                <option key={year} value={year}>
                  {year}년 접수
                </option>
              ))}
            </select>
          )}
          </>)}
          <label className="check-label picked-filter">
            <input type="checkbox" checked={filters.picked === "1"} onChange={(e) => set({ picked: e.target.checked ? "1" : "" })} />
            <Ico i={Star} filled />착수 후보만
          </label>
          {myIntakes.length > 0 && (
            <button type="button" className={reviewOnly ? "ghost small mine-toggle on" : "ghost small mine-toggle"} aria-pressed={reviewOnly}
              data-testid="review-toggle" onClick={() => setReviewOnly((v) => !v)}
              title={reviewOnly ? "다시 누르면 모든 접수를 봅니다" : "내가 검토 담당인 접수만 봅니다"}>
              내가 검토할 접수만 <b>{myIntakes.length}</b>
            </button>
          )}
          {/* 468 — 검토 담당으로 거르기(팀장): 사람마다 · 아무도 안 맡은 것 */}
          {isManager() && moreOpen && (
            <select value={filters.reviewer} onChange={(e) => set({ reviewer: e.target.value })} aria-label="검토 담당" data-testid="reviewer-filter">
              <option value="">검토 담당 전체</option>
              <option value="none">검토 담당 미지정</option>
              {reviewerNames.map((name) => <option key={name} value={name}>{name}</option>)}
            </select>
          )}
          <form
            className="inline-search"
            onSubmit={(e) => {
              e.preventDefault();
              set({ q: term.trim() });
            }}
          >
            <input
              type="search"
              value={term}
              onChange={(e) => setTerm(e.target.value)}
              placeholder="접수 번호·과제명·과제리더·소속·본문"
              aria-label="접수 찾기"
            />
          </form>
          <select value={filters.sort} onChange={(e) => set({ sort: e.target.value, order: "" })} aria-label="정렬">
            <option value="age">오래 기다린 순</option>
            <option value="received">최근 접수순</option>
            <option value="priority">중요도순</option>
            <option value="precheck">사전점검 높은 순</option>
            <option value="effect">요청 효과 큰 순</option>
            <option value="decided">최근 판정순</option>
            <option value="id">접수 번호순</option>
            <option value="reviewer">검토 담당순</option>
          </select>
          <button type="button" className={moreOpen ? "ghost small more-filters on" : "ghost small more-filters"} aria-expanded={moreOpen}
            data-testid="intake-filter-more" title="상태 · 성격 · 분류 · 중요도 · 소속 · 접수 연도 · 검토 담당"
            onClick={() => { const next = !moreOpen; setMoreOpen(next); storageSet("md-mgmt:intake-more", next ? "1" : "0"); }}>
            {moreOpen ? "거르기 접기 ▴" : "더 거르기 ▾"}{moreActive > 0 && <b className="more-count">{moreActive}</b>}
          </button>
          {narrowed && (
            <button
              className="ghost small"
              onClick={() => {
                setTerm("");
                setFilters({ ...DEFAULTS, back: filters.back });
              }}
            >
              조건 지우기
            </button>
          )}
        </div>
      </div>

      {/* 불러오기 실패는 모든 화면이 같은 판 (TODO 165) */}
      {error && <LoadError message={error} onRetry={load} />}
      {/* 받기 전에는 빈 안내 대신 (TODO 210 ②) */}
      {!data && !error && <p className="muted loading-line list-loading" role="status">불러오는 중…</p>}

      {data && data.items.length === 0 && (
        <div className="card empty-card">
          {narrowed || filters.scope !== "pool" ? (
            <EmptyState>조건에 맞는 접수가 없습니다.</EmptyState>
          ) : (
            <>
              <EmptyState>풀이 비어 있습니다.</EmptyState>
              <p className="hint">
                현업에서 받은 과제정의서를 <b>[접수 등록]</b>으로 받아 두세요. 인터뷰 기록을 쌓다가 착수가 정해지면
                상세 화면의 <b>[착수 · 과제로 승격]</b>으로 과제를 만듭니다. 반려·보류도 사유와 함께 남습니다.
              </p>
            </>
          )}
        </div>
      )}

      {/* 표는 과제목록과 **같은 자리·같은 모양** — 카드로 한 번 더 감싸지 않는다(.grid 가 제 테두리를 가진다),
          열 머리를 눌러 정렬한다 (TODO 154) */}
      {data && data.items.length > 0 && (
        <>
          <div className="table-scroll">
            <table className="grid intake-table fixed-cols">
              {/* 468 — 칸마다 폭을 **정해 둔다**(table-layout: fixed). 짧은 칸은 한 줄, 남는 폭은 과제명만 가진다.
                  전에는 글자 길이대로 늘어 좁은 화면에서 과제명이 75px 로 눌려 글자마다 줄이 바뀌고 표가 상자를 넘쳤다.
                  좁은 화면(1280 아래)에서는 성격 · 분류 · 요청 효과를 접는다(.c-class · .c-effect) */}
              <colgroup>
                <col className="col-pick" />
                <col className="col-intake-id" style={idWidth ? { width: idWidth } : undefined} />
                <col className="col-title" />
                <col className="col-leader" />
                <col className="col-reviewers" />
                <col className="col-class c-class" />
                <col className="col-priority" />
                <col className="col-precheck" />
                <col className="col-status" />
                <col className="col-received c-received" />
                <col className="col-age" />
                <col className="col-logs c-logs" />
                <col className="col-effect c-effect" />
              </colgroup>
              <thead>
                <tr>
                  <th className="pick-col" title="착수 후보" aria-label="착수 후보"><Ico i={Star} filled /></th>
                  <SortHeader {...header("id")}>접수 번호</SortHeader>
                  <SortHeader {...header("title")}>과제명</SortHeader>
                  <th className="col-leader">과제리더 · 소속</th>
                  <SortHeader {...header("reviewer")} className="col-reviewers">검토 담당</SortHeader>
                  <th className="col-class c-class">성격 · 분류</th>
                  <SortHeader {...header("priority")} className="one-line">중요도</SortHeader>
                  <SortHeader {...header("precheck", "desc")} className="num">
                    <span title="사전점검 체크리스트 — 다 매겼을 때의 합계(100점)">사전점검</span>
                  </SortHeader>
                  <SortHeader {...header("status")} className="one-line">상태</SortHeader>
                  <SortHeader {...header("received", "desc")} className="one-line c-received">접수일</SortHeader>
                  <SortHeader {...header("age")} className="num">경과</SortHeader>
                  <th className="num c-logs">검토</th>
                  <SortHeader {...header("effect", "desc")} className="num c-effect">
                    <span title="요청자 추정 — 과제로 옮기지 않습니다">요청 효과</span>
                  </SortHeader>
                </tr>
              </thead>
              <tbody>
                {data.items.filter((item) => !reviewOnly || myIntakes.includes(item.id)).map((item) => (
                  <tr key={item.id} className={[item.stale ? "stale-row" : "", myIntakes.includes(item.id) ? "mine-own" : ""].filter(Boolean).join(" ") || undefined}
                    data-intake={item.id}>
                    <td className="pick-col">
                      {/* ★ 토글은 쓰기 — 읽기 전용 공유에서는 표시만 남긴다 (TODO 208) */}
                      {item.in_pool && !isReadonly() ? (
                        <button data-write
                          className={`star ${item.picked ? "on" : ""}`}
                          onClick={() => togglePicked(item)}
                          title={item.picked ? "착수 후보에서 빼기" : "착수 후보로 표시"}
                          aria-label={item.picked ? "착수 후보에서 빼기" : "착수 후보로 표시"}
                        >
                          <Ico i={Star} filled={item.picked} />
                        </button>
                      ) : (
                        item.picked && <span className="star on"><Ico i={Star} filled /></span>
                      )}
                    </td>
                    {/* 과제의 번호 딱지(.project-id, 11px)를 빌려 쓰면 제 칸에서는 작고 흐리다 (TODO 139) */}
                    {/* 469 — 번호가 칸(최대 220px)보다 길면 말줄임 대신 하이픈 자리에서 줄을 바꾼다 — 끝의 일련번호가 가려지면 안 된다 */}
                    <td className="intake-id id-wrap">
                      <a href={screenLink(`intakes/${item.id}`)}>
                        {item.id.split("-").map((part, index, parts) => (
                          <span key={index}>{part}{index < parts.length - 1 ? "-" : ""}{index < parts.length - 1 && <wbr />}</span>
                        ))}
                      </a>
                    </td>
                    <td className="fill-col">
                      <a className="intake-title" href={screenLink(`intakes/${item.id}`)}>
                        {item.title}
                      </a>
                      {myIntakes.includes(item.id) && <span className="mine-tag own" title="내가 검토 담당인 접수">검토 담당</span>}
                      {item.status === "started" && item.project_id && (
                        <span className="muted" title={`과제 ${item.project_id} ${item.project_title ?? ""}`}> → {item.project_id}{item.project_title && item.project_title !== item.title ? ` ${item.project_title}` : ""}</span>
                      )}
                    </td>
                    <td className="col-leader wrap-cell">
                      {item.leader ?? <span className="muted">{DASH}</span>}
                      {splitPeople(item.leader ?? "").map((name) => <LeftTag key={name} name={name} />)}
                      {/* 496 — 소속은 이름 아래 한 줄(팀명이 두 줄로 끊기지 않게) */}
                      {item.leader_team && <span className="muted leader-team" title={item.leader_team}>{item.leader_team}</span>}
                    </td>
                    <ReviewersCell names={item.reviewers ?? []} />
                    {/* 496 — 성격 · 분류는 두 줄(성격 / 분류)로 말줄임 없이 */}
                    <td className="muted col-class c-class class-cell" title={[item.nature, item.category].filter(Boolean).join(" · ") || undefined}>
                      {item.nature || item.category ? <>{item.nature && <span className="class-line">{item.nature}</span>}{item.category && <span className="class-line">{item.category}</span>}</> : DASH}
                    </td>
                    <td className="one-line">{item.priority ? <span className={`priority priority-${item.priority}`}>{item.priority}</span> : <span className="muted">{DASH}</span>}</td>
                    {/* 사전점검 — 다 매겼으면 점수와 구간 점, 매기는 중이면 7/10 (TODO 155) */}
                    <td className="num precheck-col">
                      {item.precheck_score !== null ? (
                        <span title={item.precheck_band?.label}>
                          <i className={`band-dot band-${item.precheck_band?.key ?? "none"}`} />
                          {item.precheck_score}
                        </span>
                      ) : item.precheck_rated ? (
                        <span className="muted" title="평가 중">
                          {item.precheck_rated}/{item.precheck_total}
                        </span>
                      ) : (
                        <span className="muted">{DASH}</span>
                      )}
                      {item.precheck_stale && (
                        <span className="tag warn-tag precheck-stale" title="사전점검 항목 · 점수를 설정에서 고친 뒤입니다 — 이 점수는 옛 기준으로 채점한 것입니다(TODO 276)">옛 기준</span>
                      )}
                    </td>
                    <td className="one-line">
                      <span className={`intake-status intake-${item.status}`}>{item.status_label}</span>
                    </td>
                    <td className="one-line muted c-received">{item.received_on ?? DASH}</td>
                    <td className={`num ${item.stale ? "due-danger" : "muted"}`}>
                      {item.in_pool && item.age_days !== null ? sinceText(item.age_days) : DASH}
                    </td>
                    <td className="num muted c-logs">{cellCount(item.log_count)}</td>
                    <td className="num muted c-effect">{cellEffect(item.effect_request)}</td>
                  </tr>
                ))}
              </tbody>
              {/* 지금 걸러진 접수만 더한다. 사전점검 점수는 더하지 않는다 — 합이 뜻이 없다 (TODO 157) */}
              <TotalRow
                label={`합계 (${data.items.length}건)`}
                span={2}
                cells={[
                  null,
                  null,
                  null,
                  { text: DASH, className: "c-class" },
                  null,
                  null,
                  null,
                  { text: DASH, className: "c-received" },
                  null,
                  { text: cellCount(sumBy(data.items, (item) => item.log_count)), className: "num c-logs" },
                  {
                    text: cellEffect(sumBy(data.items, (item) => item.effect_request)),
                    className: "num c-effect",
                    title: "요청자 추정의 합 — 참고용입니다",
                  },
                ]}
              />
            </table>
          </div>
          <p className="hint table-foot">
            {data.items.length}건 · 경과는 접수일부터 센 날수입니다. <b>{meta.intake_stale_days}일</b>이 지나도 판정이
            없으면 빨갛게 표시됩니다(보류는 제외). 열 이름을 누르면 그 열로 정렬합니다.
          </p>
        </>
      )}
    </section>
  );
}

/** 468 · 469 — 검토 담당 칸: 이름을 **모두** 보인다(말줄임 · "외 n" 없이 — 사용자 결정). 길면 이름 사이에서 줄을 바꾼다.
 * 팀원 PC 면 내 이름을 앞에 진하게 */
function ReviewersCell({ names }: { names: string[] }) {
  if (names.length === 0) return <td className="col-reviewers muted">{DASH}</td>;
  const me = getMe().role === "member" ? getMe().name : "";
  const ordered = names.includes(me) ? [me, ...names.filter((name) => name !== me)] : names;
  return (
    <td className="col-reviewers wrap-cell" data-testid="reviewers-cell">
      {ordered.map((name, index) => (
        <span key={name} className="name-chunk">{name === me ? <b>{name}</b> : name}{index < ordered.length - 1 ? "," : ""}</span>
      ))}
    </td>
  );
}

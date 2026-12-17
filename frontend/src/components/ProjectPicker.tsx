import { useMemo, useRef, useState } from "react";
import type { StatusInfo } from "../types";

/** 490 — 과제와 (검토 중인) 접수를 함께 고른다. statusLabel 이 있으면 그대로 */
export interface PickItem { id: string; title: string; status: string; kind?: "project" | "intake"; statusLabel?: string }

/** 483 — 과제 고르기: 번호 · 이름으로 찾고, 줄마다 작은 번호 + 과제 이름 + 상태(머리 띠 검색과 같은 느낌) */
const flat = (text: string) => text.toLowerCase().replace(/\s+/g, "");

export default function ProjectPicker({ projects, statuses = [], value, onPick, placeholder = "과제 번호 · 이름으로 찾기", testId, autoFocus }: {
  projects: PickItem[];
  statuses?: StatusInfo[];
  value: string;
  onPick: (id: string) => void;
  placeholder?: string;
  testId?: string;
  autoFocus?: boolean;
}) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const listRef = useRef<HTMLUListElement>(null);
  const chosen = projects.find((p) => p.id === value);

  const matches = useMemo(() => {
    const q = flat(query);
    const hits = q ? projects.filter((p) => flat(p.id).includes(q) || flat(p.title).includes(q)) : projects;
    // 진행 중 과제를 먼저(접히는 상태 — 완료 · 중단 — 는 뒤로), 그다음 최근 번호
    const done = new Set(statuses.filter((s) => s.collapsed).map((s) => s.key));
    return [...hits].sort((a, b) => Number(done.has(a.status)) - Number(done.has(b.status)) || b.id.localeCompare(a.id)).slice(0, 30);
  }, [projects, statuses, query]);
  const label = (p: PickItem) => p.statusLabel ?? statuses.find((s) => s.key === p.status)?.label ?? p.status;

  const pick = (p: PickItem) => { onPick(p.id); setQuery(""); setOpen(false); };
  const move = (step: number) => {
    const next = Math.max(0, Math.min(matches.length - 1, active + step));
    setActive(next);
    listRef.current?.children[next]?.scrollIntoView({ block: "nearest" });
  };

  return (
    <span className="project-picker">
      <input value={open ? query : chosen ? "" : query} placeholder={chosen ? "바꾸려면 찾기" : placeholder} data-testid={testId} autoComplete="off" autoFocus={autoFocus}
        onFocus={() => { setOpen(true); setActive(0); }}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        onChange={(e) => { setQuery(e.target.value); setOpen(true); setActive(0); }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); move(1); }
          else if (e.key === "ArrowUp") { e.preventDefault(); move(-1); }
          else if (e.key === "Enter") { e.preventDefault(); if (open && matches[active]) pick(matches[active]); }
          else if (e.key === "Escape") { setOpen(false); setQuery(""); }
        }} />
      {chosen && !open && (
        <span className="project-picker-chosen" data-testid={testId ? `${testId}-chosen` : undefined}>
          <small className="muted">{chosen.id}</small> {chosen.kind === "intake" && <span className="tag intake-tag">접수</span>} {chosen.title}
        </span>
      )}
      {open && (
        <ul className="project-picker-list" ref={listRef} role="listbox" data-testid={testId ? `${testId}-list` : undefined}>
          {matches.length === 0 && <li className="muted project-picker-empty">맞는 과제가 없습니다.</li>}
          {matches.map((p, index) => (
            <li key={p.id} role="option" aria-selected={index === active} className={index === active ? "on" : ""}
              onMouseDown={(e) => { e.preventDefault(); pick(p); }} onMouseEnter={() => setActive(index)}>
              <small className="project-picker-id">{p.id}</small>
              <span className="project-picker-title">{p.title}</span>
              {/* 495 — 접수는 딱지 하나("접수" 또는 "접수 · 검토 중")로 — 종류와 상태가 둘 다 "접수"라 반복되었다 */}
              {p.kind === "intake"
                ? <span className="tag intake-tag">{label(p) === "접수" ? "접수" : `접수 · ${label(p)}`}</span>
                : <span className="tag">{label(p)}</span>}
            </li>
          ))}
        </ul>
      )}
    </span>
  );
}

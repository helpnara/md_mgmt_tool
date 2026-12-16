import { useMemo, useRef, useState } from "react";
import type { Project } from "../types";

/** 483 — 과제 고르기: 번호 · 이름으로 찾고, 줄마다 작은 번호 + 과제 이름 + 상태(머리 띠 검색과 같은 느낌) */
const flat = (text: string) => text.toLowerCase().replace(/\s+/g, "");

export default function ProjectPicker({ projects, value, onPick, placeholder = "과제 번호 · 이름으로 찾기", testId }: {
  projects: Project[];
  value: string;
  onPick: (id: string) => void;
  placeholder?: string;
  testId?: string;
}) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const listRef = useRef<HTMLUListElement>(null);
  const chosen = projects.find((p) => p.id === value);

  const matches = useMemo(() => {
    const q = flat(query);
    const hits = q ? projects.filter((p) => flat(p.id).includes(q) || flat(p.title).includes(q)) : projects;
    // 진행 중 과제를 먼저, 그다음 최근 번호
    return [...hits].sort((a, b) => Number(a.status === "완료") - Number(b.status === "완료") || b.id.localeCompare(a.id)).slice(0, 30);
  }, [projects, query]);

  const pick = (p: Project) => { onPick(p.id); setQuery(""); setOpen(false); };
  const move = (step: number) => {
    const next = Math.max(0, Math.min(matches.length - 1, active + step));
    setActive(next);
    listRef.current?.children[next]?.scrollIntoView({ block: "nearest" });
  };

  return (
    <span className="project-picker">
      <input value={open ? query : chosen ? "" : query} placeholder={chosen ? "바꾸려면 찾기" : placeholder} data-testid={testId} autoComplete="off"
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
          <small className="muted">{chosen.id}</small> {chosen.title}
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
              <span className="tag">{p.status}</span>
            </li>
          ))}
        </ul>
      )}
    </span>
  );
}

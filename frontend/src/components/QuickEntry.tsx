import { useEffect, useState } from "react";
import { PenLine } from "lucide-react";
import Ico from "./Ico";
import ProjectPicker, { type PickItem } from "./ProjectPicker";
import { api } from "../api";
import { getMe, isManager } from "../me";
import { projectLink } from "../nav";
import type { StatusInfo } from "../types";

/**
 * 503 U4 — 홈 [오늘 한 일 적기]. 진행일지는 과제목록 → 과제 → [기록 추가] 세 번이었다.
 * 누르면 과제 고르기(내 과제 먼저 · 진행 중 먼저 · 번호 · 이름으로 찾기) → 고르면 그 과제의 **새 기록 편집기가 열린 채**로 간다.
 * 팀원은 자기가 담당인 과제만 보인다(쓸 수 있는 것만).
 */
export default function QuickEntry({ statuses }: { statuses: StatusInfo[] }) {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<PickItem[] | null>(null);

  useEffect(() => {
    if (!open || items) return;
    const me = getMe();
    api.listProjects({ year: "all" }).then((projects) => {
      const mine = (p: { id: string; owners: string[] }) => p.owners.includes(me.name) || (me.projects ?? []).includes(p.id);
      const usable = isManager() ? projects : projects.filter(mine);
      // 내 과제를 먼저 — ProjectPicker 는 진행 중을 먼저 · 번호 큰 순으로 다시 늘어놓으므로 내 것은 앞에 둔 채 넘긴다
      const ordered = [...usable.filter(mine), ...usable.filter((p) => !mine(p))];
      setItems(ordered.map((p) => ({ id: p.id, title: p.title, status: p.status })));
    }).catch(() => setItems([]));
  }, [open, items]);

  if (!open) {
    return (
      <button type="button" className="quick-entry-open" data-testid="quick-entry" onClick={() => setOpen(true)}>
        <Ico i={PenLine} />오늘 한 일 적기
      </button>
    );
  }
  return (
    <div className="quick-entry" data-testid="quick-entry-box">
      <span className="quick-entry-label">어느 과제에 적을까요?</span>
      {items === null ? <span className="muted">불러오는 중…</span> : (
        <ProjectPicker projects={items} statuses={statuses} value="" testId="quick-entry-pick" autoFocus
          onPick={(id) => { window.location.hash = projectLink(id, { write: 1 }); }} />
      )}
      <button type="button" className="ghost small" onClick={() => setOpen(false)}>닫기</button>
    </div>
  );
}

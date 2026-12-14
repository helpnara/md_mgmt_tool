/**
 * 팀원 화면의 "내 과제" (TODO 454).
 *
 * 공유가 먼저다 — **거르지 않고 표시한다.** 좁혀 보기는 [내 과제만] 을 누를 때만(기본 꺼짐).
 * * 담당(담당자 칸에 이름) = "내 과제" 진한 표시 · 참여([담당과 역할]에만 이름, 넘겨준 과제 등) = "참여" 옅은 표시.
 * * 팀원 PC 에만. 팀장 · 서버 PC 는 전체를 보므로, 읽기 전용 공유는 사람을 모르므로 표시하지 않는다.
 * 번호 목록은 `/api/me` 의 `projects`(담당) · `joined`(참여)에서 — 화면마다 담당자를 따로 받지 않는다.
 */
import { getMe } from "./me";

export type MyPart = "own" | "joined" | null;

export function myPart(projectId: string): MyPart {
  const me = getMe();
  if (me.role !== "member") return null;
  if (me.projects.includes(projectId)) return "own";
  if ((me.joined ?? []).includes(projectId)) return "joined";
  return null;
}

/** 표시를 쓰는 PC 인가 — 팀원이고 담당 · 참여 과제가 하나라도 있을 때 */
export function showsMine(): boolean {
  const me = getMe();
  return me.role === "member" && (me.projects.length > 0 || (me.joined ?? []).length > 0);
}

export const isMine = (projectId: string): boolean => myPart(projectId) !== null;

/** 줄에 붙이는 이름표 — 왼쪽 색 띠(`.mine-own` · `.mine-joined`) */
export function mineClass(projectId: string): string {
  const part = myPart(projectId);
  return part ? `mine-${part}` : "";
}

/** 줄 안의 작은 딱지 — 색만이 아니라 글로도 */
export function MineTag({ id }: { id: string }) {
  const part = myPart(id);
  if (!part) return null;
  return part === "own"
    ? <span className="mine-tag own" title="내가 담당인 과제">내 과제</span>
    : <span className="mine-tag joined" title="[담당과 역할]에 내 이름이 있는 과제(넘겨준 과제 등)">참여</span>;
}

/** [내 과제만 n] — 누르면 내 것만, 다시 누르면 전체. 팀원 PC 에만 선다 */
export function MineToggle({ on, count, onToggle }: { on: boolean; count: number; onToggle: () => void }) {
  if (!showsMine()) return null;
  return (
    <button type="button" className={on ? "ghost small mine-toggle on" : "ghost small mine-toggle"} aria-pressed={on}
      data-testid="mine-toggle" onClick={onToggle}
      title={on ? "다시 누르면 팀 전체 과제를 봅니다" : "내가 담당 · 참여한 과제만 봅니다(다른 팀원 과제는 숨김)"}>
      내 과제만 <b>{count}</b>
    </button>
  );
}

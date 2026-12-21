import { useEffect, useRef, useState, type ReactNode } from "react";
import { MoreHorizontal } from "lucide-react";

/**
 * 494 — 머리 · 편집기의 단추가 네 개 넘게 늘어서던 곳: 주 단추만 보이고 나머지는 [⋯] 메뉴로.
 * 안의 단추는 원래 단추 그대로(같은 이름 · 같은 권한 속성) — 메뉴를 열었을 때만 그려진다.
 * 삭제처럼 위험한 것은 맨 아래 구분선 뒤(`danger` 칸)에 둔다. 메뉴 안 단추를 누르면 메뉴가 닫힌다.
 * `writeOnly` — 안의 단추가 모두 쓰기용이면 [⋯]에도 같은 속성을 붙여 읽기 전용 화면에서 빈 메뉴가 서지 않게.
 */
export default function MoreMenu({ children, danger, label = "더 보기", writeOnly = false, ownerOnly = false, testId = "more-menu", small = false }: {
  children?: ReactNode;
  danger?: ReactNode;
  label?: string;
  writeOnly?: boolean;
  ownerOnly?: boolean;
  testId?: string;
  /** 516 — 작은 단추 줄(28)에 놓일 때. 기본은 일반 높이(36) */
  small?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => { if (box.current && !box.current.contains(event.target as Node)) setOpen(false); };
    const esc = (event: KeyboardEvent) => { if (event.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, [open]);
  return (
    <div className="more-menu" ref={box}>
      <button type="button" className={small ? "ghost small more-menu-button" : "ghost more-menu-button"} aria-label={label} title={label} aria-haspopup="menu" aria-expanded={open}
        data-testid={testId} {...(writeOnly ? { "data-write": true } : {})} {...(ownerOnly ? { "data-owner-only": true } : {})}
        onClick={() => setOpen((value) => !value)}>
        <MoreHorizontal size={18} aria-hidden="true" />
      </button>
      {open && (
        <div className="more-menu-panel" role="menu"
          onClick={(event) => { if ((event.target as HTMLElement).closest("button")) setOpen(false); }}>
          {children}
          {danger && <div className="more-menu-danger">{danger}</div>}
        </div>
      )}
    </div>
  );
}

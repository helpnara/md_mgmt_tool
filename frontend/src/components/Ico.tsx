import type { LucideIcon } from "lucide-react";

/** 486 5번 — 화면 글 속 기호(📎 ★ ☆ ☐ ✓ ⚠ …)를 같은 굵기의 선 아이콘으로. 꾸밈이라 화면 낭독기에는 숨긴다 */
export default function Ico({ i: Icon, filled = false, size = 15, className = "" }: { i: LucideIcon; filled?: boolean; size?: number; className?: string }) {
  return <Icon size={size} strokeWidth={2} aria-hidden="true" className={`btn-ico${className ? ` ${className}` : ""}`} fill={filled ? "currentColor" : "none"} />;
}

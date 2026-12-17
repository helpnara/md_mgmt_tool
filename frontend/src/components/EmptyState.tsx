import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { Inbox } from "lucide-react";

/** 486 7번 — 빈 화면 한 벌: 작은 그림 + 한 줄 + (있으면) 단추 하나. 화면마다 회색 글 한 줄이던 것을 같은 모양으로 */
export default function EmptyState({ icon: Icon = Inbox, children, action, testId }: { icon?: LucideIcon; children: ReactNode; action?: ReactNode; testId?: string }) {
  return (
    <div className="empty-state" data-testid={testId}>
      <span className="empty-icon" aria-hidden="true"><Icon size={20} /></span>
      <p>{children}</p>
      {action && <div className="form-actions">{action}</div>}
    </div>
  );
}

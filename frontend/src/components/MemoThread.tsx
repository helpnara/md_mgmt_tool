import { useState } from "react";
import { MessageSquare } from "lucide-react";
import { api } from "../api";
import { attempt } from "../notify";
import { isReadonly } from "../readonly";
import { canEditProject, getMe, isManager } from "../me";
import Ico from "./Ico";
import type { MemoMark } from "./ProjectDetailParts";
import LikeButton, { memoKey, type LikePerson } from "./LikeButton";

/** 514 B3 — 메모 하나와 그 답들. 파일의 줄 차례가 곧 묶음이다(답은 위로 가장 가까운 메모의 것, 서버 entry_memos.threads 와 같은 규칙) */
export type MemoGroup = { memo: MemoMark; answers: MemoMark[] };
export function groupMemos(marks: MemoMark[]): MemoGroup[] {
  const out: MemoGroup[] = [];
  for (const mark of marks) {
    if (mark.kind === "memo" || out.length === 0 || out[out.length - 1].memo.kind !== "memo") out.push({ memo: mark, answers: [] });
    else out[out.length - 1].answers.push(mark);
  }
  return out;
}

/** 514 B3 · B4 — 답할 메모인가: 답이 없고, 쓴 사람 말고 누가 👍 를 누르지도 않은 메모(서버 entry_memos.open_memos 와 같은 규칙) */
export function isOpenMemo(group: MemoGroup, likes?: Record<string, LikePerson[]>): boolean {
  if (group.memo.kind !== "memo" || group.answers.length > 0) return false;
  return !(likes?.[memoKey(group.memo)] ?? []).some((person) => person.name !== group.memo.by);
}

/** 답할 메모들 — 답이 없는 메모(👍 로 끝난 것 빼고). 일지 머리의 [답하기] · [답할 메모 N] 이 센다 */
export function openMemos(marks: MemoMark[], likes?: Record<string, LikePerson[]>): MemoGroup[] {
  return groupMemos(marks).filter((group) => isOpenMemo(group, likes));
}

/** 한 줄 입력 — Enter 로 올리고 Esc 로 닫는다. 창(prompt)을 띄우지 않고 그 자리에서 쓴다 */
function MemoInput({ label, submit, onDone, testid }: {
  label: string; submit: (text: string) => Promise<unknown>; onDone: (posted: boolean) => void; testid: string;
}) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const clean = text.trim();
  async function send() {
    if (!clean || busy) return;
    setBusy(true);
    const ok = await attempt(() => submit(clean));
    setBusy(false);
    if (ok) onDone(true);
  }
  return (
    <form className="memo-form" data-testid={testid} onSubmit={(event) => { event.preventDefault(); void send(); }}>
      <input type="text" value={text} maxLength={1000} autoFocus aria-label={label} placeholder={label}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => { if (event.key === "Escape") { event.stopPropagation(); onDone(false); } }} />
      <button type="submit" className="ghost small" disabled={!clean || busy}>{busy ? "올리는 중…" : "올리기"}</button>
      <button type="button" className="ghost small" onClick={() => onDone(false)}>취소</button>
    </form>
  );
}

/**
 * 진행일지의 팀장 메모 · 답 — **게시판 댓글처럼** (514 B3, 느린 가족 TODO 38 의 메모 부분).
 *
 * 전에는 답이 늘 일지 끝에 붙어 "마지막 메모" 에만 답할 수 있었다. 이제 답이 없는 메모마다 [답하기]가 있고, 답은 그 메모 바로 아래에 달린다.
 * 팀장 메모는 팀장 쪽만 고치고 지우며, 답이 달린 메모를 지우면 그 답도 함께 지운다(남은 답이 앞 메모의 답처럼 보이지 않게).
 * 팀원은 담당 과제 일지의 메모에 답하고, 자기 답만 고치고 지운다. 514 B4 — 메모 · 답마다 [👍](왼쪽) · 단추는 오른쪽.
 */
export default function MemoThread({ entryId, projectId, marks, likes, me, canLike, onChanged }: {
  entryId: number; projectId: string; marks: MemoMark[];
  likes?: Record<string, LikePerson[]>; me: string; canLike: boolean; onChanged: () => void;
}) {
  // 지금 열린 답 칸 — 메모의 차례(index)
  const [replying, setReplying] = useState<number | null>(null);
  const canAnswer = canEditProject(projectId) && !isReadonly();
  const groups = groupMemos(marks);
  if (groups.length === 0) return null;

  function line(mark: MemoMark, group: MemoGroup | null) {
    const mine = (mark.kind === "memo" ? isManager() : isManager() || (canEditProject(projectId) && mark.by === getMe().name)) && !isReadonly();
    const answers = group?.answers.length ?? 0;
    return (
      <div className={`memo-line memo-${mark.kind}`}>
        <span className="memo-kind">{mark.kind === "memo" ? <><Ico i={MessageSquare} />팀장 메모</> : "↳ 답"}</span>
        {group && isOpenMemo(group, likes) && <span className="memo-wait" data-testid="memo-wait">답 기다림</span>}
        <span className="muted">{mark.date} · {mark.by}</span>
        <span className="memo-text">{mark.text}</span>
        <span className="memo-foot">
          <LikeButton people={likes?.[memoKey(mark)]} me={me} testid="memo-like" what={mark.kind === "memo" ? "이 메모" : "이 답"} canPress={canLike}
            onToggle={(on) => api.likeEntry(entryId, on, memoKey(mark)).then(onChanged)} />
          <span className="memo-actions">
            {mark.kind === "memo" && answers === 0 && canAnswer && replying !== mark.index && (
              <button type="button" className="ghost small" data-testid="memo-reply" onClick={() => setReplying(mark.index)}>답하기</button>
            )}
            {mine && (
              <>
                <button type="button" className="ghost small" data-testid="memo-edit"
                  onClick={async () => {
                    const text = window.prompt(mark.kind === "memo" ? "메모 고치기" : "답 고치기", mark.text);
                    if (text === null || text.trim() === mark.text) return;
                    if (await attempt(() => api.editEntryMemo(entryId, mark.index, text, mark.text))) onChanged();
                  }}>수정</button>
                <button type="button" className="ghost small danger" data-testid="memo-delete"
                  onClick={async () => {
                    const what = mark.kind === "memo" ? "메모" : "답";
                    const tail = answers > 0 ? `\n달린 답 ${answers}건도 함께 지워집니다.` : "";
                    if (!window.confirm(`이 ${what}을 지울까요?\n"${mark.text}"${tail}`)) return;
                    if (await attempt(() => api.deleteEntryMemo(entryId, mark.index, mark.text))) onChanged();
                  }}>삭제</button>
              </>
            )}
          </span>
        </span>
      </div>
    );
  }

  return (
    <ul className="memo-thread" data-testid="memo-thread">
      {groups.map((group) => (
        <li key={group.memo.index} className={isOpenMemo(group, likes) ? "memo-group open" : "memo-group"} data-testid="memo-group">
          {line(group.memo, group.memo.kind === "memo" ? group : null)}
          {group.answers.map((answer) => <div key={answer.index}>{line(answer, null)}</div>)}
          {replying === group.memo.index && (
            <div className="memo-line memo-answer">
              <span className="memo-kind">↳ 답</span>
              <MemoInput label="답을 한 줄로 적어 주세요 — Enter 로 올리고 Esc 로 닫습니다" testid="memo-reply-form"
                submit={(text) => api.answerEntryMemoAt(entryId, group.memo.index, text, group.memo.text)}
                onDone={(posted) => { setReplying(null); if (posted) onChanged(); }} />
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}

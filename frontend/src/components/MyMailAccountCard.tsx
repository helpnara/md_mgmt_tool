import { useEffect, useState } from "react";
import { KeyRound } from "lucide-react";
import { api } from "../api";
import { notifyError, notifyInfo } from "../notify";
import type { MailTestResult } from "../types";
import IconTitle from "./IconTitle";
import Ico from "./Ico";
import { Check } from "lucide-react";

interface MyAccount { owner: string; user: string; has_password: boolean; common: { protocol: string; host: string; port: number; security: string; folder: string }; common_ready: boolean }

/** 501 [내 메일 계정] — 각자 자기 PC 에서 자기 사용자 이름 · 비밀번호만. 공통 접속 정보(서버 주소 · 방식)는 서버 PC 관리자가 한 번 */
export default function MyMailAccountCard() {
  const [stored, setStored] = useState<MyAccount | null>(null);
  const [user, setUser] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState<"" | "save" | "test">("");
  const [result, setResult] = useState<MailTestResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fill = (data: MyAccount) => { setStored(data); setUser(data.user); setPassword(""); };
  useEffect(() => { api.myMailAccount().then(fill).catch((err: Error) => setError(err.message)); }, []);
  const dirty = stored !== null && (user.trim() !== stored.user || password !== "");

  const save = async (extra: { clear_password?: boolean } = {}) => {
    setBusy("save");
    try {
      fill(await api.saveMyMailAccount({ user: user.trim(), ...(password ? { password } : {}), ...extra }));
      notifyInfo(extra.clear_password ? "내 메일 비밀번호를 지웠습니다." : "내 메일 계정을 저장했습니다.");
    } catch (err) {
      notifyError((err as Error).message);
    } finally {
      setBusy("");
    }
  };
  const test = async () => {
    setBusy("test"); setResult(null); setError(null);
    try { setResult(await api.testMyMailAccount()); } catch (err) { setError((err as Error).message); } finally { setBusy(""); }
  };

  if (!stored) return <section className="card"><p className="muted loading-line" role="status">{error ?? "불러오는 중…"}</p></section>;
  return (
    <section className="card my-mail-card" data-testid="my-mail-card">
      <IconTitle icon={KeyRound}>내 메일 계정 — {stored.owner}</IconTitle>
      <p className="hint">
        메일 초안함이 <b>내 받은편지함</b>을 읽을 때 쓰는 사용자 이름 · 비밀번호(썬더버드 계정의 받는 서버와 같게). 비밀번호는 서버 PC 의 비밀 파일에만 남고 화면에는 돌아오지 않습니다.
        {stored.common_ready
          ? <> 공통 접속: {stored.common.protocol.toUpperCase()} · {stored.common.host}:{stored.common.port}</>
          : <> <b className="warn-text">공통 접속 정보(서버 주소)가 아직 없습니다 — 서버 PC 의 설정 › 연동에서 먼저.</b></>}
      </p>
      <div className="my-mail-fields">
        <label>사용자 이름
          <input value={user} placeholder="보통 메일 주소 전체" data-testid="my-mail-user" autoComplete="off" onChange={(e) => setUser(e.target.value)} />
        </label>
        <label>비밀번호
          <input type="password" autoComplete="new-password" value={password} data-testid="my-mail-password"
            placeholder={stored.has_password ? "저장됨 — 바꿀 때만 적기" : "메일 비밀번호"} onChange={(e) => setPassword(e.target.value)} />
        </label>
      </div>
      {error && <p className="error" data-testid="my-mail-error">{error}</p>}
      {result && <p className="hint llm-ok" data-testid="my-mail-result"><Ico i={Check} />{result.steps.join(" → ")} · {result.elapsed_ms.toLocaleString()}ms · 메일 {result.total.toLocaleString()}통</p>}
      <div className="form-actions">
        {stored.has_password && (
          <button type="button" className="ghost danger" disabled={busy !== ""}
            onClick={() => { if (window.confirm("저장된 내 메일 비밀번호를 지울까요?")) void save({ clear_password: true }); }}>비밀번호 지우기</button>
        )}
        <button type="button" className="ghost" disabled={busy !== "" || dirty || !stored.user || !stored.has_password || !stored.common_ready}
          title={dirty ? "먼저 저장해 주세요" : undefined} data-testid="my-mail-test" onClick={() => void test()}>{busy === "test" ? "확인 중…" : "연결 시험"}</button>
        <button type="button" className="primary" disabled={busy !== "" || !dirty} data-testid="my-mail-save" onClick={() => void save()}>
          {busy === "save" ? "저장 중…" : "저장"}
        </button>
      </div>
    </section>
  );
}

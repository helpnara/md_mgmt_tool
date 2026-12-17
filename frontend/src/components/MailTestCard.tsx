import { useEffect, useState } from "react";
import Ico from "./Ico";
import { Mail, Check } from "lucide-react";
import { api } from "../api";
import { notifyError, notifyInfo } from "../notify";
import type { MailSettings, MailTestResult } from "../types";
import IconTitle from "./IconTitle";
import CardIntro from "./CardIntro";

// 476 — 방식 × 보안의 보통 포트(사내 Exchange 는 POP3 · SSL 995 만 연 곳이 있다)
const PORTS: Record<MailSettings["protocol"], Record<MailSettings["security"], number>> = {
  imap: { ssl: 993, starttls: 143, none: 143 },
  pop3: { ssl: 995, starttls: 110, none: 110 },
};

/**
 * 설정 › 시험 — 메일 서버(IMAP) 연결 시험 (TODO 475 · 474 의 1단계). 관리자(서버 PC)만.
 * 서버 PC 에서 사내 메일 서버에 닿는지 · 로그인이 되는지 · 폴더 목록 · 최근 메일 10통 머리를 본다. 메일은 읽기만 한다.
 */
export default function MailTestCard() {
  const [stored, setStored] = useState<MailSettings | null>(null);
  const [form, setForm] = useState({ protocol: "imap" as MailSettings["protocol"], host: "", port: "993", security: "ssl" as MailSettings["security"],
    verify_tls: true, user: "", folder: "INBOX", password: "" });
  const [busy, setBusy] = useState<"" | "save" | "test">("");
  const [result, setResult] = useState<MailTestResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const fill = (data: MailSettings) => {
    setStored(data);
    setForm({ protocol: data.protocol, host: data.host, port: String(data.port), security: data.security, verify_tls: data.verify_tls,
      user: data.user, folder: data.folder, password: "" });
  };
  useEffect(() => {
    api.mailSettings().then(fill).catch((err: Error) => setError(err.message));
  }, []);

  const dirty = stored !== null && (form.protocol !== stored.protocol || form.host.trim() !== stored.host || form.port !== String(stored.port) || form.security !== stored.security
    || form.verify_tls !== stored.verify_tls || form.user.trim() !== stored.user || form.folder.trim() !== stored.folder || form.password !== "");

  const save = async (extra: { clear_password?: boolean } = {}) => {
    setBusy("save");
    try {
      fill(await api.saveMailSettings({
        protocol: form.protocol, host: form.host.trim(), port: Number(form.port) || PORTS[form.protocol][form.security], security: form.security, verify_tls: form.verify_tls,
        user: form.user.trim(), folder: form.folder.trim() || "INBOX", ...(form.password ? { password: form.password } : {}), ...extra,
      }));
      notifyInfo(extra.clear_password ? "메일 비밀번호를 지웠습니다." : "메일 서버 설정을 저장했습니다.");
    } catch (err) {
      notifyError((err as Error).message);
    } finally {
      setBusy("");
    }
  };

  const test = async () => {
    setBusy("test");
    setResult(null);
    setError(null);
    try {
      setResult(await api.mailTest());
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
    }
  };

  if (!stored) return <section className="card mail-card"><p className="muted loading-line" role="status">{error ?? "불러오는 중…"}</p></section>;
  return (
    <section className="card mail-card llm-card" data-testid="mail-settings">
      <IconTitle icon={Mail}>메일 서버 연결(IMAP · POP3)</IconTitle>
      <CardIntro id="mail-settings">
        메일 → 진행일지 초안(474)의 1단계입니다. <b>서버 PC</b> 가 사내 메일 서버(Exchange 의 IMAP, 또는 IMAP 이 막혀 있으면 POP3 — 보통 995)에 붙어, 닿는지 · 로그인이 되는지 ·
        폴더 목록 · 고른 폴더의 최근 메일 10통 머리(제목 · 보낸 사람 · 날짜 · 첨부 수)를 봅니다. 메일은 <b>읽기만</b> 합니다 — 지우거나 옮기지 않고 읽음 표시도 바꾸지 않습니다.
        주소 · 포트 · 보안 · 사용자 이름은 썬더버드 계정 설정의 <b>받는 서버</b>와 같게 적습니다. 설정과 비밀번호는 데이터 폴더 밖 <code>{stored.config_file}</code> 에만 두어
        백업 · 내보내기에 섞이지 않고, 화면에는 비밀번호를 보이지 않습니다.
      </CardIntro>
      <p className="hint">계정 주인: <b>{stored.owner}</b> <span className="muted">(지금은 팀장 한 사람 — 팀원은 안정화 뒤에)</span></p>
      <div className="mail-grid">
        <label>방식
          <select value={form.protocol} data-testid="mail-protocol"
            onChange={(e) => { const protocol = e.target.value as MailSettings["protocol"]; setForm({ ...form, protocol, port: String(PORTS[protocol][form.security]) }); }}>
            <option value="imap">IMAP</option>
            <option value="pop3">POP3</option>
          </select>
        </label>
        <label className="mail-host">서버 주소
          <input value={form.host} placeholder="mail.회사.com" data-testid="mail-host" onChange={(e) => setForm({ ...form, host: e.target.value })} />
        </label>
        <label>보안
          <select value={form.security} data-testid="mail-security"
            onChange={(e) => { const security = e.target.value as MailSettings["security"]; setForm({ ...form, security, port: String(PORTS[form.protocol][security]) }); }}>
            <option value="ssl">SSL/TLS</option>
            <option value="starttls">STARTTLS</option>
            <option value="none">없음(권하지 않음)</option>
          </select>
        </label>
        <label>포트
          <input type="number" min={1} max={65535} value={form.port} data-testid="mail-port" onChange={(e) => setForm({ ...form, port: e.target.value })} />
        </label>
        <label className="mail-user">사용자 이름
          <input value={form.user} placeholder="썬더버드의 사용자 이름(보통 메일 주소 전체)" data-testid="mail-user" autoComplete="off"
            onChange={(e) => setForm({ ...form, user: e.target.value })} />
        </label>
        <label className="mail-pass">비밀번호
          <input type="password" autoComplete="new-password" value={form.password} data-testid="mail-password"
            placeholder={stored.has_password ? "저장됨 — 바꿀 때만 적기" : "메일 비밀번호"}
            onChange={(e) => setForm({ ...form, password: e.target.value })} />
        </label>
        <label className="mail-folder">폴더
          {form.protocol === "pop3" ? (
            // POP3 에는 폴더가 없다 — 받은편지함만
            <input value="받은편지함(POP3 는 폴더가 없음)" disabled data-testid="mail-folder" />
          ) : (
            <input value={form.folder} list="mail-folder-options" data-testid="mail-folder" placeholder="INBOX"
              onChange={(e) => setForm({ ...form, folder: e.target.value })} />
          )}
          <datalist id="mail-folder-options">{(result?.folders ?? []).map((name) => <option key={name} value={name} />)}</datalist>
        </label>
      </div>
      <label className="check-label">
        <input type="checkbox" checked={form.verify_tls} onChange={(e) => setForm({ ...form, verify_tls: e.target.checked })} />
        <span>인증서 확인 <span className="muted">— 사내 인증서라 연결이 막히면 끄고 시험</span></span>
      </label>
      {error && <p className="error" data-testid="mail-error">{error}</p>}
      {result && (
        <div className="mail-result" data-testid="mail-result">
          <p className="hint llm-ok">
            <Ico i={Check} />{result.steps.join(" → ")} · {result.elapsed_ms.toLocaleString()}ms · 폴더 {result.folders.length}개 · '{result.folder}' 메일 {result.total.toLocaleString()}통
          </p>
          {result.welcome && <p className="hint">서버 첫인사: <code>{result.welcome}</code></p>}
          {result.capabilities.length > 0 && <p className="hint">서버 기능: <code>{result.capabilities.join(" ")}</code></p>}
          {result.protocol === "pop3" && (
            <p className="hint" data-testid="mail-pop3-note">
              POP3 는 폴더가 없어 받은편지함만 봅니다. 메일은 지우지 않고 머리만 받았습니다{result.uidl ? " · 메일 고유 번호(UIDL)를 받을 수 있어 다음 단계에서 같은 메일을 두 번 저장하지 않게 막을 수 있습니다" : ""}.
              첨부는 머리만으로 셀 수 없어 "있음"으로만 표시합니다.
            </p>
          )}
          {result.messages.length > 0 ? (
            <div className="table-scroll">
              <table className="grid mail-table" data-testid="mail-messages">
                <thead><tr><th>날짜</th><th>보낸 사람</th><th className="fill-col">제목</th><th className="num">첨부</th></tr></thead>
                <tbody>
                  {result.messages.map((m, index) => (
                    <tr key={`${m.date}-${index}`}>
                      <td className="nowrap muted">{m.date}</td>
                      <td className="nowrap" title={m.address}>{m.from}</td>
                      <td className="fill-col">{m.subject}</td>
                      <td className="num">{m.attachments !== null ? (m.attachments || "-") : m.has_attachments ? "있음" : "-"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <p className="muted">이 폴더에 메일이 없습니다.</p>}
        </div>
      )}
      <div className="form-actions">
        {stored.has_password && (
          <button type="button" className="ghost danger" disabled={busy !== ""}
            onClick={() => { if (window.confirm("저장된 메일 비밀번호를 지울까요?")) void save({ clear_password: true }); }}>비밀번호 지우기</button>
        )}
        <button type="button" className="ghost" disabled={busy !== "" || dirty || !stored.host} title={dirty ? "먼저 저장해 주세요" : undefined}
          data-testid="mail-test" onClick={() => void test()}>{busy === "test" ? "확인 중…" : "연결 시험"}</button>
        <button type="button" className="primary" disabled={busy !== "" || !dirty} data-testid="mail-save" onClick={() => void save()}>
          {busy === "save" ? "저장 중…" : "저장"}
        </button>
      </div>
    </section>
  );
}

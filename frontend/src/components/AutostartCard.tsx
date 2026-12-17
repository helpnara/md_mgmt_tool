import { useEffect, useState } from "react";
import { Power } from "lucide-react";
import { api } from "../api";
import { notifyError, notifyInfo } from "../notify";
import IconTitle from "./IconTitle";

/** 503 S1 — PC 를 켜면 프로그램도 함께 켜기(서버 PC · 윈도우만). 시작프로그램 폴더에 run.bat 을 부르는 파일 하나 — 끄면 지운다 */
export default function AutostartCard() {
  const [state, setState] = useState<{ supported: boolean; enabled: boolean; path: string | null } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.autostart().then(setState).catch(() => setState(null)); }, []);
  if (!state || !state.supported) return null;
  const flip = async (on: boolean) => {
    setBusy(true);
    try {
      setState(await api.setAutostart(on));
      notifyInfo(on ? "PC 를 켜면 프로그램도 함께 켜집니다." : "PC 를 켤 때 함께 켜지 않습니다.");
    } catch (err) {
      notifyError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="card" data-testid="autostart-card">
      <IconTitle icon={Power}>PC 를 켜면 함께 켜기</IconTitle>
      <p className="hint">서버 PC 가 다시 켜진 뒤 프로그램이 꺼져 있으면 팀 모두가 못 쓰고 메일 자동 가져오기 · 자동 백업도 멈춥니다. 켜 두면 윈도우에 로그인할 때 <code>run.bat</code> 이 작은 창으로 함께 켜집니다(관리자 권한 · 레지스트리 없이 — 끄면 그 파일을 지웁니다).</p>
      <label className="check-label">
        <input type="checkbox" checked={state.enabled} disabled={busy} data-testid="autostart-toggle" onChange={(e) => void flip(e.target.checked)} />
        PC 를 켜면 함께 켜기
      </label>
      {state.enabled && state.path && <p className="hint">자리: <code>{state.path}</code></p>}
    </div>
  );
}

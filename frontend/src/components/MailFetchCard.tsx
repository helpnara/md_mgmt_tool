import { useEffect, useState } from "react";
import { Inbox } from "lucide-react";
import { api } from "../api";
import { notifyError, notifyInfo } from "../notify";
import type { MailFetchOptions } from "../types";
import IconTitle from "./IconTitle";

const DAY_CHOICES = [7, 14, 30];

/** 478 — 메일 가져오기 방식(477 · 474 6절)을 설정 › 연동으로. 서버 PC · 팀장 PC 모두(비밀번호 없는 값만) */
export default function MailFetchCard() {
  const [options, setOptions] = useState<MailFetchOptions | null>(null);
  const load = () => { api.mailDrafts({ status: "", q: "", project: "" }).then((l) => setOptions(l.options)).catch(() => setOptions(null)); };
  useEffect(load, []);
  const save = (body: Partial<Pick<MailFetchOptions, "fetch_mode" | "interval_min" | "days_default">>) => {
    api.saveMailOptions(body).then((next) => { setOptions(next); notifyInfo("메일 가져오기 방식을 저장했습니다."); })
      .catch((err: Error) => notifyError(err.message));
  };
  return (
    <section className="card" data-testid="mail-fetch-card">
      <IconTitle icon={Inbox}>메일 가져오기</IconTitle>
      <p className="hint">메일 초안함의 [새 메일 가져오기] 방식 · 기본 기간. 메일 서버 주소 · 계정은 서버 PC 의 [메일 서버 연결]에서.</p>
      {!options ? <p className="muted loading-line" role="status">불러오는 중…</p> : (
        <div className="mail-fetch-options">
          <label className="check-label"><input type="radio" name="mail-mode-set" checked={options.fetch_mode === "manual"}
            onChange={() => save({ fetch_mode: "manual" })} /> 누를 때만(수동)</label>
          <label className="check-label" title="분류 기록이 쌓여 규칙이 자리 잡은 뒤 켭니다(474)">
            <input type="radio" name="mail-mode-set" disabled checked={options.fetch_mode === "auto"} /> 일정 주기(자동) — 사용 기간 뒤에 켬
          </label>
          <label className="inline-label">주기
            <select value={options.interval_min} onChange={(e) => save({ interval_min: Number(e.target.value) })}>
              {options.intervals.map((n) => <option key={n} value={n}>{n < 60 ? `${n}분` : `${n / 60}시간`}</option>)}
            </select>
          </label>
          <label className="inline-label">기본 기간
            <select value={options.days_default} data-testid="mail-days-default" onChange={(e) => save({ days_default: Number(e.target.value) })}>
              {DAY_CHOICES.map((n) => <option key={n} value={n}>{n}일</option>)}
            </select>
          </label>
          <span className="hint">자동은 최소 15분 · 새 메일만 · 근무 시간만. 지금은 누를 때만 가져옵니다.</span>
        </div>
      )}
    </section>
  );
}

import { Inbox, Monitor, UserCog } from "lucide-react";
import { getMe, isManager } from "../me";
import FontSizeToggle from "./FontSizeToggle";
import IconTitle from "./IconTitle";
import MailFetchCard from "./MailFetchCard";
import MyMailAccountCard from "./MyMailAccountCard";

/**
 * 480 [내 설정] — 사람마다 다른 값을 한 자리에. 팀장 · 팀원 PC 모두(팀원 PC 는 관리자 설정을 못 연다).
 * 지금: 내 메일 계정(501) · 내 메일 가져오기 방식(팀원별 초안함) · 화면(글자 크게 — 이 PC 의 브라우저에 기억).
 * 앞으로 개인 값이 늘면 여기에 카드로 더한다.
 */
export default function MySettings() {
  const me = getMe();
  const person = me.role === "member" || me.role === "leader" || me.role === "owner";
  return (
    <section className="my-settings" data-testid="my-settings">
      <h1><IconTitle icon={UserCog}>내 설정</IconTitle></h1>
      <p className="hint">{me.name ? <><b>{me.name}</b> 님의 값만 보이고 고칩니다 — </> : null}메일 계정 · 메일 가져오기 · 화면처럼 사람마다 다른 것. 팀 전체 설정은 서버 PC 의 [설정]에서.</p>
      {!person ? <p className="muted">명부에 등록된 PC 에서 열면 내 설정이 보입니다.</p> : (
        <div className="settings-grid llm-test">
          <MyMailAccountCard />
          {(isManager() || me.role === "member") && <MailFetchCard />}
          {/* 502 — 내 메일 초안함(팀원은 자기 계정 · 자기 담당 과제) */}
          <section className="card" data-testid="my-mail-box-card">
            <IconTitle icon={Inbox}>내 메일 초안함</IconTitle>
            <p className="hint">내 받은편지함의 메일을 진행일지 초안으로 모읍니다 — 과제를 골라 저장(팀원은 내가 담당인 과제 · 검토 담당인 접수에만).</p>
            <div className="form-actions"><a className="button-like primary" href="#/mail" data-testid="my-mail-box-link">메일 초안함 열기</a></div>
          </section>
          <section className="card" data-testid="my-screen-card">
            <IconTitle icon={Monitor}>화면</IconTitle>
            <p className="hint">글자를 한 단계 크게(머리 띠의 [가+] 와 같음). 이 PC 의 브라우저에 기억합니다 — 다른 PC 에서는 따로 정합니다.</p>
            <div className="form-actions"><span className="muted">글자 크기</span><FontSizeToggle /></div>
          </section>
        </div>
      )}
    </section>
  );
}

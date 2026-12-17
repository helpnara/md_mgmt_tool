import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import type { BackupStatus } from "../types";
import { formatBytes } from "../upload";
import FolderPicker from "./FolderPicker";
import { useEditedUnsaved } from "../util";
import { numberProblem } from "../inputRules";
import { enterToSave } from "./enterSave";
import CardIntro from "./CardIntro";
import { CalendarClock } from "lucide-react";
import RunningLine from "./RunningLine";
import IconTitle from "./IconTitle";
import { useNotifyError } from "../notify";

/** 서버와 같은 범위 (TODO 214 F12 · F14) — 일 · 주기는 1~999, 주 · 월은 0~999(0 = 그 층은 안 씀) */
const RANGES = {
  keep: { min: 1, max: 999, integer: true },
  weekly: { min: 0, max: 999, integer: true },
  monthly: { min: 0, max: 999, integer: true },
  hours: { min: 1, max: 999, integer: true },
} as const;

/**
 * 자동 백업 — 바깥쪽 안전망.
 *
 * 이전 버전 보관(`.versions`)은 잘못 고쳤을 때를 막아 주지만 **데이터 폴더 안에 있다.**
 * PC가 고장 나면 함께 없어진다. 여기서 정한 폴더로 한 벌을 내보낸다 —
 * 그 폴더를 네트워크 드라이브나 외장 디스크로 잡으면 곧바로 "다른 곳에 한 벌"이 된다.
 */
export default function BackupCard() {
  const [status, setStatus] = useState<BackupStatus | null>(null);
  const [dir, setDir] = useState("");
  // 층을 나눠 남긴다 — 일 · 주 · 월 (TODO 119)
  // 칸의 글 그대로 들고 있는다 — 숫자로 바로 바꾸면 빈 칸이 0 이 되어 400 이었다 (TODO 214 F12)
  const [keep, setKeep] = useState("7");
  const [weekly, setWeekly] = useState("4");
  const [monthly, setMonthly] = useState("6");
  const [hours, setHours] = useState("24");
  // 자동 백업에서 첨부를 빼고 문서만 (TODO 202 · 197 ③) — 첨부가 GB 면 한 벌이 너무 크다
  const [skipAssets, setSkipAssets] = useState(false);
  const [dir2, setDir2] = useState("");   // 503 S3 — 둘째 백업 위치
  const [checking, setChecking] = useState(false);
  // 마지막으로 불러온 값 — 이것과 다르면 "저장 안 함" (TODO 211 ②)
  const [saved, setSaved] = useState<Record<string, unknown> | null>(null);
  // 목록은 최근 세 줄만. 나머지는 눌러서 편다.
  const [showAll, setShowAll] = useState(false);
  const [busy, setBusy] = useState(false);
  const [backingUp, setBackingUp] = useState(false);
  /** 폴더 고르기를 펼쳤나 (TODO 97). 경로를 손으로 치지 않아도 되게 한다. */
  const [picking, setPicking] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const setError = useNotifyError(); // 351 — 실행 오류는 화면 아래 알림 한 곳으로

  const load = useCallback(() => {
    Promise.all([api.backupStatus(), api.settings().catch(() => null)])
      .then(([data, settings]) => {
        const skip = Boolean(settings?.backup_skip_assets);
        setStatus(data);
        setDir(data.directory);
        const loaded = {
          keep: String(data.keep_daily ?? data.keep),
          weekly: String(data.keep_weekly ?? 0),
          monthly: String(data.keep_monthly ?? 0),
          hours: String(data.every_hours),
        };
        setKeep(loaded.keep);
        setWeekly(loaded.weekly);
        setMonthly(loaded.monthly);
        setHours(loaded.hours);
        setSkipAssets(skip);
        const second = String(settings?.backup_dir2 ?? "");
        setDir2(second);
        setSaved({ dir: data.directory, dir2: second, ...loaded, skipAssets: skip });
      })
      .catch((err: Error) => setError(err.message));
  }, []);

  useEffect(load, [load]);
  // 고치다 메뉴를 누르면 묻는다 (TODO 211 ②)
  useEditedUnsaved("settings:backup", { dir, dir2, keep, weekly, monthly, hours, skipAssets }, saved, busy);

  // 칸 옆에서 먼저 (TODO 214 U4 · U5)
  const problems = {
    keep: numberProblem(keep, RANGES.keep),
    weekly: numberProblem(weekly, RANGES.weekly),
    monthly: numberProblem(monthly, RANGES.monthly),
    hours: numberProblem(hours, RANGES.hours),
  };
  const hasProblem = Object.values(problems).some(Boolean);

  async function save() {
    if (hasProblem) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.saveSettings({
        backup_dir: dir.trim(),
        backup_dir2: dir2.trim(),
        backup_keep: Number(keep),
        backup_keep_weekly: Number(weekly),
        backup_keep_monthly: Number(monthly),
        backup_every_hours: Number(hours),
        backup_skip_assets: skipAssets,
      });
      setNotice(dir.trim() ? "저장했습니다. [지금 백업]으로 한 번 확인해 보세요." : "자동 백업을 껐습니다.");
      load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card wide backup-card" onKeyDown={enterToSave(() => void save(), !busy && !hasProblem)}>
      <IconTitle icon={CalendarClock}>자동 백업</IconTitle>
      <CardIntro id="backup">
        정한 폴더로 <b>전체 자료를 zip 한 벌</b>씩 내보냅니다. 폴더를 <b>네트워크 드라이브나
        외장 디스크</b>로 잡으면 PC가 고장 나도 자료가 남습니다.
        <br />
        프로그램이 <b>켜져 있는 동안</b> 주기마다 확인해서, 때가 되면 저절로 한 벌 남깁니다.
        폴더를 비우면 자동 백업이 꺼집니다.
      </CardIntro>

      <div className="form-row">
        <label className="grow">
          백업 폴더
          <span className="input-with-button">
            {/* placeholder 를 중괄호로 감싼 이유 — JSX 의 따옴표 문자열은 이스케이프를
                풀지 않아 "\\" 가 화면에 두 글자로 그대로 보였다. */}
            <input
              value={dir}
              onChange={(event) => setDir(event.target.value)}
              placeholder={"예: D:\\백업\\과제이력  또는  \\\\공유서버\\백업"}
              spellCheck={false}
            />
            {/* 경로를 손으로 치면 오타 한 글자에 막힌다. 눌러서 고르는 길을 연다 (TODO 97). */}
            {/* 455 — 입력 칸 바로 옆 단추는 같은 높이(36). 작은 단추(28)라 칸보다 위로 떠 있었다 */}
            <button className="ghost" onClick={() => setPicking((open) => !open)}>
              {picking ? "닫기" : "폴더 고르기"}
            </button>
          </span>
        </label>
        {/* 층을 나눠 남긴다 (TODO 119). 하루 한 벌씩 열흘치만 남기면 되돌릴 수 있는
            범위가 열흘이다 — 같은 개수로 훨씬 긴 기간을 덮으려고 층을 나눈다. */}
        {/* 최대값 표시는 서버와 같게 999 (TODO 214 F12 — 예전 표시 99 · 52 · 36 은 서버와 달랐다) */}
        <label>
          일
          <input
            type="number" min={1} max={999} step={1} value={keep}
            title="최근 며칠치를 그대로 남길지 (1~999)"
            onChange={(event) => setKeep(event.target.value)}
            aria-invalid={problems.keep ? true : undefined}
          />
          {problems.keep && <span className="field-error">{problems.keep}</span>}
        </label>
        <label>
          주
          <input
            type="number" min={0} max={999} step={1} value={weekly}
            title="그 앞은 주마다 한 벌씩 몇 주 (0 = 안 씀)"
            onChange={(event) => setWeekly(event.target.value)}
            aria-invalid={problems.weekly ? true : undefined}
          />
          {problems.weekly && <span className="field-error">{problems.weekly}</span>}
        </label>
        <label>
          월
          <input
            type="number" min={0} max={999} step={1} value={monthly}
            title="그 앞은 달마다 한 벌씩 몇 달 (0 = 안 씀)"
            onChange={(event) => setMonthly(event.target.value)}
            aria-invalid={problems.monthly ? true : undefined}
          />
          {problems.monthly && <span className="field-error">{problems.monthly}</span>}
        </label>
        <label>
          주기 (시간)
          <input
            type="number"
            min={1}
            max={999}
            step={1}
            value={hours}
            onChange={(event) => setHours(event.target.value)}
            aria-invalid={problems.hours ? true : undefined}
          />
          {problems.hours && <span className="field-error">{problems.hours}</span>}
        </label>
      </div>
      <p className="hint backup-range-hint">일 · 주기는 1~999, 주 · 월은 0~999 (0 이면 그 층은 쓰지 않습니다).</p>

      <label className="check-label backup-skip-assets">
        <input type="checkbox" checked={skipAssets} onChange={(event) => setSkipAssets(event.target.checked)} />
        <span>
          <b>자동 백업에서 첨부 빼기 (문서만)</b>
          <span className="hint">
            첨부(그림 · 엑셀 · PPT)가 많아 한 벌이 너무 크거나 오래 걸리면 켭니다. 진행일지 · 보고 · 개요 같은 문서만 남습니다 —
            첨부는 따로 복사해 두세요.
          </span>
        </span>
      </label>

      {picking && (
        <FolderPicker
          value={dir}
          onClose={() => setPicking(false)}
          onPick={(path) => {
            setDir(path);
            setPicking(false);
            // 고른 것만으로는 아직 아무 일도 일어나지 않는다. 다음 걸음을 말해 준다.
            setNotice("폴더를 골랐습니다. [저장]을 눌러야 적용됩니다.");
          }}
        />
      )}

      {notice && <p className="hint notice">{notice}</p>}

      {status && status.enabled && !status.reachable && (
        <p className="form-error">
          백업 폴더에 닿지 못합니다. 네트워크 드라이브가 끊겼거나 폴더가 사라졌을 수 있습니다.
        </p>
      )}

      {status && status.last && (
        <p className="hint">
          마지막 시도 {status.last.at}{" "}
          {status.last.ok ? (
            <span className="backup-ok">
              성공 · {status.last.file}
              {(status.last.skipped ?? 0) > 0 && (
                <span className="form-warn"> · 백업하는 동안 옮겨진 파일 {status.last.skipped}개가 빠졌습니다 — 다음 백업이 다시 담습니다</span>
              )}
            </span>
          ) : (
            <span className="backup-fail">실패 · {status.last.error}</span>
          )}
        </p>
      )}

      {status && status.count > 0 && (
        <>
          {/* 개수보다 **덮는 범위**가 백업의 뜻이다 (TODO 119) */}
          <p className="hint" data-testid="backup-coverage">
            보관 중인 백업 <b>{status.count}</b>개 · {formatBytes(status.total_bytes)}
            {status.oldest && (
              <>
                {" "}· <b>{status.oldest}</b> 까지 되돌릴 수 있습니다
              </>
            )}
          </p>
          <ul className="backup-list">
            {(showAll ? status.recent : status.recent.slice(0, 3)).map((item) => (
              <li key={item.name}>
                <span className="backup-when">{item.at}</span>
                <code>{item.name}</code>
                <span className="muted">{formatBytes(item.size_bytes)}</span>
              </li>
            ))}
          </ul>
          {status.count > status.recent.length && !showAll && (
            <p className="hint">
              최근 것만 세웠습니다. 나머지 {status.count - 3}개는 백업 폴더에 있습니다.
            </p>
          )}
          {status.recent.length > 3 && (
            <button className="ghost small" onClick={() => setShowAll((on) => !on)}>
              {showAll ? "접기" : `최근 ${status.recent.length}개 모두 보기`}
            </button>
          )}
        </>
      )}

      <p className="hint">
        <b>백업 폴더를 데이터 폴더 안에 둘 수 없습니다</b> — 백업이 다음 백업에 담겨 계속 커집니다.
      </p>
      {status?.same_disk && !(status.second && !status.second.same_disk) && (
        <p className="warn-text" data-testid="backup-same-disk">백업 폴더가 데이터와 <b>같은 디스크</b>에 있습니다 — 그 디스크가 고장 나면 원본과 백업이 함께 사라집니다. 아래 둘째 위치를 다른 디스크로 잡아 주세요.</p>
      )}
      {/* 503 S3 — 둘째 백업 위치(외장 디스크 · 공유 폴더). 같은 파일을 한 벌 더, 보관 규칙 같음 */}
      <label className="grow">
        둘째 백업 위치 <span className="muted">(선택 — 외장 디스크 · 공유 폴더, 만든 백업을 한 벌 더 복사)</span>
        <input value={dir2} data-testid="backup-dir2" onChange={(event) => setDir2(event.target.value)} placeholder={"예: E:\\백업2  또는  \\\\공유서버\\백업2"} />
      </label>
      {status?.second && (
        <p className={status.second.last && !status.second.last.ok ? "warn-text" : "hint"} data-testid="backup-second">
          둘째 위치 {status.second.reachable ? `${status.second.count}개` : "— 닿지 않음"}
          {status.second.last && (status.second.last.ok ? ` · 마지막 복사 ${status.second.last.at.replace("T", " ")}` : ` · 마지막 복사 실패 — ${status.second.last.error}`)}
          {status.second.same_disk && " · 데이터와 같은 디스크입니다"}
        </p>
      )}
      {/* 503 S2 — 되살릴 수 있는지 점검: 가장 새 백업을 실제로 열어 파일마다 끝까지 읽는다(30일마다 저절로) */}
      {status?.enabled && (
        <p className={status.check && !status.check.ok ? "warn-text" : "hint"} data-testid="backup-check">
          {status.check
            ? (status.check.ok
              ? <>되살릴 수 있음 — {status.check.at.replace("T", " ")} 에 {status.check.file} 을 열어 파일 {status.check.files}개 · 문서 {status.check.docs}개를 끝까지 읽었습니다</>
              : <>되살리기 점검 실패 — {status.check.message}</>)
            : "아직 되살리기 점검을 하지 않았습니다"}
          {` · ${status.check_every_days ?? 30}일마다 저절로 점검`}
        </p>
      )}
      {/* 504 — 되살리기 점검은 백업 파일을 끝까지 읽는다(몇 GB 면 몇 분). 무엇을 하는 중인지 · 얼마나 읽었는지 */}
      {checking && <p className="hint" data-testid="backup-check-doing">가장 새 백업 파일을 열어 안의 파일을 하나씩 끝까지 읽어 보는 중입니다 — 백업이 크면 몇 분 걸립니다. 다른 화면을 써도 됩니다.</p>}
      <RunningLine active={checking} runKey="backup-check" label="되살리기 점검" />

      <div className="form-actions">
        {/* 505 — [지금 점검]은 늘 이 줄에(전에는 점검 결과 글 끝에 붙어 있어, 그 줄이 안 그려지면 단추도 없었다) */}
        <button type="button" className="ghost" disabled={checking || busy || !status?.enabled} data-testid="backup-check-now"
          title={status?.enabled ? "가장 새 백업 파일을 열어 끝까지 읽어 봅니다(되살릴 수 있는지)" : "백업 폴더를 정하고 저장하면 쓸 수 있습니다"}
          onClick={async () => {
            setChecking(true);
            try { await api.backupCheck(); load(); } catch (err) { setError((err as Error).message); } finally { setChecking(false); }
          }}>{checking ? "점검 중…" : "지금 점검"}</button>
        <button className="ghost" disabled={busy || !status?.enabled} onClick={async () => {
          setBusy(true);
          setBackingUp(true);
          setError(null);
          setNotice(null);
          try {
            const result = await api.backupNow();
            setNotice(`${result.file} 를 남겼습니다 (${formatBytes(result.bytes)}).`);
            load();
          } catch (err) {
            setError((err as Error).message);
          } finally {
            setBusy(false);
            setBackingUp(false);
          }
        }}>
          {backingUp ? "백업 중…" : "지금 백업"}
        </button>
        <button disabled={busy || hasProblem} onClick={() => void save()}>
          {busy && !backingUp ? "저장 중…" : "저장"}
        </button>
      </div>
      {/* 데이터 전체를 zip 으로 — 파일 n / N · 크기 · 남은 시간 (TODO 268) */}
      <RunningLine active={backingUp} runKey="backup-run" label="지금 백업" />
    </div>
  );
}

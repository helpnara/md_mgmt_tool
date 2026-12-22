import { useEffect, useState } from "react";
import { api } from "../api";
import Modal from "./Modal";

/** 518 — 한 해 진행일지를 과제 × 주차 엑셀로 내려받기. 해를 고르고 [내려받기](서버 · 팀장 PC 만 — 막는 것은 서버) */
export default function WeeklyExcelDialog({ onClose }: { onClose: () => void }) {
  const [years, setYears] = useState<number[] | null>(null);
  const [year, setYear] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.weeklyExcelYears().then((data) => {
      setYears(data.years);
      setYear(data.years.length ? String(data.years[0]) : "");
    }).catch((err: Error) => setError(err.message));
  }, []);
  return (
    <Modal label="주차별 엑셀" onClose={onClose} className="name-dialog" testId="weekly-excel-dialog">
      <h2>주차별 엑셀</h2>
      <p className="hint">
        그 해에 진행일지를 쓴 과제가 한 줄씩, 주요이슈가 주차마다 한 칸씩 들어갑니다. 진행일지의 <b>계획</b>은 빼고 넣고,
        너무 길어 한 칸에 안 들어가는 일지는 제목 옆에 붉은 글씨로 <b>확인필요</b>라고 적습니다.
      </p>
      {error && <p className="error">{error}</p>}
      {years?.length === 0 && <p className="muted">아직 진행일지가 없어 내려받을 것이 없습니다.</p>}
      {years === null && !error && <p className="muted loading-line" role="status">불러오는 중…</p>}
      <div className="form-actions">
        {years && years.length > 0 && (
          <label className="inline-label">연도
            <select value={year} data-testid="weekly-excel-year" onChange={(event) => setYear(event.target.value)}>
              {years.map((item) => <option key={item} value={item}>{item}년</option>)}
            </select>
          </label>
        )}
        <button type="button" className="ghost" onClick={onClose}>닫기</button>
        {year && (
          <button type="button" className="primary" data-testid="weekly-excel-download" onClick={() => {
            const link = document.createElement("a");
            link.href = `/api/weekly-excel?year=${year}`;
            link.download = "";
            document.body.append(link);
            link.click();
            link.remove();
            onClose();
          }}>내려받기</button>
        )}
      </div>
    </Modal>
  );
}

"""AI 요약 프롬프트 (TODO 71 · T14 (가)안).

핵심은 **도구가 AI 를 부르지 않는다**는 것이다. 여기서 지키는 것은 셋이다.
  1. 붙여넣을 글에 과제·기간·진행 내용이 빠짐없이 담긴다
  2. 앞뒤에 붙는 글을 설정에서 바꿀 수 있다
  3. 설정을 비우면 기본 지시문이 쓰인다
"""
from __future__ import annotations


def _project(client, title="고강도 열연강판 소재 개발"):
    return client.post("/api/projects", json={"title": title, "status": "in_progress"}).json()


def _report(client, project_id, date="2026-09-08", audience="전사 주요업무 보고"):
    return client.post(
        f"/api/projects/{project_id}/reports/draft",
        json={"report_date": date, "audience": audience},
    ).json()


def test_prompt_carries_the_facts_and_the_body(client):
    project = _project(client)
    client.post(
        f"/api/projects/{project['id']}/entries",
        json={"date": "2026-09-02", "title": "1차 압연 시험", "body": "## 내용\n\n인장강도 780MPa 확보\n"},
    )
    report = _report(client, project["id"])

    text = client.get(f"/api/reports/{report['id']}/ai-prompt").json()["text"]

    assert "고강도 열연강판 소재 개발" in text
    assert project["id"] in text
    assert "보고일: 2026-09-08" in text
    assert "피보고자: 전사 주요업무 보고" in text
    # 진행 내용이 통째로 실려야 요약할 거리가 있다.
    assert "인장강도 780MPa 확보" in text
    assert "--- 진행 내용 ---" in text


def test_default_instruction_is_used_when_the_setting_is_empty(client):
    from app.services.ai_prompt import DEFAULT_PREFIX

    report = _report(client, _project(client)["id"])
    text = client.get(f"/api/reports/{report['id']}/ai-prompt").json()["text"]
    assert text.startswith(DEFAULT_PREFIX.split("\n")[0])


def test_the_user_prompt_wins_and_sits_front_and_back(client):
    """사용자가 쓰던 프롬프트를 그대로 넣을 자리다. 위·아래 둘 다."""
    client.put(
        "/api/settings",
        json={"ai_prompt_prefix": "우리 팀 보고 서식대로 요약해줘.", "ai_prompt_suffix": "표로 만들어줘."},
    )
    report = _report(client, _project(client)["id"])
    text = client.get(f"/api/reports/{report['id']}/ai-prompt").json()["text"]

    assert text.startswith("우리 팀 보고 서식대로 요약해줘.")
    assert text.rstrip().endswith("표로 만들어줘.")
    # 기본 지시문은 밀려난다 — 둘이 겹쳐 나오면 AI 가 무엇을 따를지 알 수 없다.
    assert "3~5줄로 요약해 주세요" not in text


def test_empty_body_says_so_instead_of_going_silent(client):
    """진행 내용이 없는 채로 복사하면, 붙여넣은 쪽에서 이유를 알 수 있어야 한다."""
    project = _project(client)
    report = _report(client, project["id"])
    client.patch(f"/api/reports/{report['id']}", json={"body": "  "})

    text = client.get(f"/api/reports/{report['id']}/ai-prompt").json()["text"]
    assert "(진행 내용이 비어 있습니다)" in text


def test_missing_report_is_a_404(client):
    assert client.get("/api/reports/999999/ai-prompt").status_code == 404


def test_prompt_levels_sil_bonbu_jeonsa(client):
    """458 — 서식을 실 · 본부 · 전사 주요업무로 나눠 고른다. 실은 예전 두 칸 그대로, 본부 · 전사는 따로(비우면 그 단계 기본)."""
    project = _project(client)
    report = _report(client, project["id"])
    url = f"/api/reports/{report['id']}/ai-prompt"
    sil, bonbu, jeonsa = (client.get(url, params={"level": lv}).json()["text"] for lv in ("sil", "bonbu", "jeonsa"))
    assert "3~5줄" in sil and "본부 주요업무" in bonbu and "전사 주요업무" in jeonsa
    assert client.get(url).json()["text"] == sil                                   # 고르지 않으면 실
    assert client.get(url, params={"level": "team"}).status_code == 422            # 모르는 단계
    # 단계마다 따로 저장 — 실(예전 칸)을 바꿔도 본부 · 전사는 그대로
    assert client.put("/api/settings", json={"ai_prompt_prefix": "실 지시문", "ai_prompt_bonbu_prefix": "본부 지시문",
                                             "ai_prompt_jeonsa_suffix": "표 없이 문장으로."}).status_code == 200
    assert client.get(url).json()["text"].startswith("실 지시문")
    assert client.get(url, params={"level": "bonbu"}).json()["text"].startswith("본부 지시문")
    jeonsa = client.get(url, params={"level": "jeonsa"}).json()["text"]
    assert "전사 주요업무" in jeonsa and jeonsa.rstrip().endswith("표 없이 문장으로.")
    defaults = client.get("/api/settings/defaults").json()["ai_prompt_prefixes"]
    assert set(defaults) == {"sil", "bonbu", "jeonsa"}


def test_prompt_carries_past_frozen_reports_newest_first(client):
    """462 — 초안 + 이 과제의 지난 확정 보고(최근 것부터, 기본 3건). 작성 중인 다른 초안 · 다른 과제 · 뒤 날짜는 넣지 않는다."""
    project = _project(client)
    other = _project(client, "다른 과제")
    ids = {}
    for date, audience, body in [("2026-07-01", "본부장", "7월 보고 본문"), ("2026-08-01", "전사 주요업무 보고", "8월 보고 본문"),
                                 ("2026-08-15", "본부장", "8월 중순 본문"), ("2026-06-01", "본부장", "6월 보고 본문")]:
        made = _report(client, project["id"], date=date, audience=audience)
        client.patch(f"/api/reports/{made['id']}", json={"body": body})
        client.post(f"/api/reports/{made['id']}/freeze")
        ids[date] = made["id"]
    client.patch(f"/api/reports/{ids['2026-08-01']}", json={"feedback": "원가 근거를 보완할 것"})
    other_report = _report(client, other["id"], date="2026-08-10")
    client.patch(f"/api/reports/{other_report['id']}", json={"body": "다른 과제 본문"})
    client.post(f"/api/reports/{other_report['id']}/freeze")
    draft = _report(client, project["id"], date="2026-09-08")
    url = f"/api/reports/{draft['id']}/ai-prompt"

    text = client.get(url).json()["text"]
    assert "--- 지난 보고(최근 것부터)" in text
    order = [text.index(word) for word in ("8월 중순 본문", "8월 보고 본문", "7월 보고 본문")]
    assert order == sorted(order)                                       # 최근 것부터
    assert "6월 보고 본문" not in text                                  # 기본 3건
    assert "다른 과제 본문" not in text                                 # 같은 과제만
    assert "받은 지시: 원가 근거를 보완할 것 (아직 답하지 않음)" in text
    assert text.index("--- 진행 내용 ---") < text.index("--- 지난 보고")   # 이번 진행 다음
    assert "6월 보고 본문" in client.get(url, params={"past": 5}).json()["text"]
    assert "--- 지난 보고" not in client.get(url, params={"past": 0}).json()["text"]
    # 지난 보고 쪽에서 프롬프트를 만들면 그보다 뒤의 보고는 들지 않는다
    assert "8월 중순 본문" not in client.get(f"/api/reports/{ids['2026-08-01']}/ai-prompt").json()["text"]


def test_prompt_carries_project_info_and_overview(client):
    """526 — 과제 상세의 정보와 개요를 참고로 함께. 적지 않은 칸 · 서식의 안내 문장 · 비워 둔 구분 · 첨부는 넣지 않는다."""
    project = client.post("/api/projects", json={
        "title": "원단위 절감", "status": "in_progress", "start_date": "2026-03-02", "due_date": "2026-12-20", "owners": ["김민준"],
        "effect_expected": 3.5, "tags": ["원가"], "partners": [{"team": "제강생산기술팀", "people": ["박도윤"]}],
        "body": "## 배경\n\n원단위가 경쟁사보다 높음\n\n## 목표\n\n> 무엇을 달성하면 끝인지 — 가능하면 수치로 (성과지표: KPI · 현수준 · 목표)\n\n"
                "## 추진내용\n\n### 1단계\n\n- 계측기 설치\n- [도면.pdf](assets/도면.pdf)\n"}).json()
    report = _report(client, project["id"])
    client.patch(f"/api/reports/{report['id']}", json={"body": "이번 주 시험 완료"})
    for level in ("sil", "bonbu", "jeonsa"):
        text = client.get(f"/api/reports/{report['id']}/ai-prompt", params={"level": level}).json()["text"]
        info = text.split("--- 과제 상세 정보(참고) ---\n")[1].split("\n\n---")[0].split("\n")
        assert info[0] == "상태: 진행중" and "기간: 2026-03-02 ~ 2026-12-20" in info and "담당: 김민준" in info
        assert "유관부서: 제강생산기술팀 (박도윤)" in info and "효과 (억원/년): 기대 3.5" in info and "태그: 원가" in info
        assert not any(line.startswith(("과제 번호", "등록", "접수", "그룹", "후속")) for line in info)
        overview = text.split("--- 과제 개요(참고) ---\n")[1].split("\n\n---")[0]
        assert overview == "## 배경\n원단위가 경쟁사보다 높음\n## 추진내용\n### 1단계\n- 계측기 설치"
        assert "달성한 결과처럼 쓰지 마세요" in text
        assert text.index("과제 상세 정보(참고)") < text.index("과제 개요(참고)") < text.index("--- 진행 내용 ---") < text.index("이번 주 시험 완료")


def test_untouched_overview_is_left_out(client):
    """개요가 서식 그대로면 안내 문장이 본문인 양 들어가지 않는다."""
    report = _report(client, _project(client)["id"])
    text = client.get(f"/api/reports/{report['id']}/ai-prompt").json()["text"]
    assert "--- 과제 개요(참고) ---" not in text and "이 줄을 지우고" not in text and "--- 과제 상세 정보(참고) ---" in text

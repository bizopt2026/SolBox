"""준비 단계 배지와 상세 화면의 진행 막대."""
import re

from app import ontology

from app.models import Partner, Solution


def _make(db, stage, name="S"):
    s = Solution(name=name, stage=stage, created_by_id=1)
    db.add(s)
    db.commit()
    return s


def test_list_shows_a_badge_per_stage(user_client, db):
    for i, stage in enumerate(("intake", "tapping", "survey", "boxed", "hold")):
        _make(db, stage, f"S{i}")
    html = user_client.get("/solutions?view=table").text
    for stage, name in (("intake", "아이템 접수"), ("tapping", "고객 반응 확인"), ("survey", "수요조사"), ("boxed", "제안 준비됨"), ("hold", "보류")):
        row = html.split(f">S{list(ontology.STAGES).index(stage)}</a>")[1].split("</tr>")[0]
        mark = re.search(r'<td class="col-sec c-one">(.*?)</td>', row, re.S).group(1)
        assert f"<span>{name}</span>" in mark and mark.count('class="on"') == (list(ontology.STAGE_FLOW).index(stage) + 1 if stage in ontology.STAGE_FLOW else 0)  # 배지 대신 막대와 글자 (2027-01-01)


def test_home_stage_counts_use_badges(user_client, db):
    _make(db, "survey")
    html = user_client.get("/").text
    assert 'data-stage="survey"' in html and 'data-stage="hold"' in html  # 흐름 띠(시안: 글자 이름표, 배지 아님)
    assert re.search(r'class="flow-cell"[^>]*data-stage="survey"', html)


def test_partner_detail_lists_solution_stage(user_client, db):
    p = Partner(name="P")
    db.add(p)
    db.flush()
    s = _make(db, "tapping")
    s.partner_id = p.id
    db.commit()
    assert '<span class="lr-key">고객 반응 확인</span>' in user_client.get(f"/partners/{p.id}").text


def test_detail_stage_bar_marks_current_and_past(user_client, db):
    s = _make(db, "survey")
    html = user_client.get(f"/solutions/{s.id}").text
    bar = re.search(r'<form[^>]*class="stagebar".*?</form>', html, re.S).group(0)
    assert bar.count('aria-current="step"') == 1
    assert re.search(r'class="step current"[^>]*aria-current="step"[^>]*value="survey"|value="survey"[^>]*aria-current="step"', bar)
    assert bar.count("done") == 2  # 접수, 태핑
    assert 'value="hold"' in html.split('id="h-side"')[1].split("</form>")[0]  # 보류는 "더 보기" 의 "다른 단계로" 에 (새 모양 2027-01-01)
    assert '<p class="sr-only">현재 단계: <strong>수요조사</strong></p>' in html


def test_hold_has_no_current_step_in_the_bar(user_client, db):
    s = _make(db, "hold")
    html = user_client.get(f"/solutions/{s.id}").text
    bar = re.search(r'<form[^>]*class="stagebar".*?</form>', html, re.S).group(0)
    assert bar.count('aria-current="step"') == 0 and bar.count("done") == 0  # 단계 길 밖이라 지금 단계도 지난 단계도 없고
    assert '현재 단계: <strong>보류</strong>' in html and "<b>잠시 멈췄어요</b>" in html  # 멈춘 것은 길 위에 글로 (새 모양 2027-01-01)


def test_extra_solution_choices_show_stage_badge(user_client, db):
    _make(db, "hold")
    from app.models import Customer
    db.add(Customer(name="c"))
    db.commit()
    assert 'class="badge tone-slate" data-code="hold"' in user_client.get("/proposals/new").text


def test_current_step_is_disabled_and_same_stage_post_writes_nothing(user_client, db, settings):
    s = _make(db, "survey")
    html = user_client.get(f"/solutions/{s.id}").text
    assert re.search(r'value="survey"[^>]*aria-current="step" disabled', html)
    assert html.split('class="stagebar"')[1].split("</form>")[0].count("disabled") == 1  # 단계 막대 안에서는 지금 단계 하나만 (AI 꺼짐으로 잠긴 AI 동료 버튼은 따로)
    card = settings.knowledge_dir / "solutions" / str(s.id) / "card.md"
    assert not card.exists()
    r = user_client.post(f"/solutions/{s.id}/stage", data={"stage": "survey"}, follow_redirects=False)
    assert r.status_code == 303 and not card.exists()  # 쓰기·사본 갱신 없음
    user_client.post(f"/solutions/{s.id}/stage", data={"stage": "boxed"})
    assert card.exists()


def test_past_steps_carry_a_check_prefix(user_client, db):
    s = _make(db, "survey")
    html = user_client.get(f"/solutions/{s.id}").text
    past = {re.search(r'value="(\w+)"', b).group(1): '<span class="sp-dot" aria-hidden="true">✓</span>' in b for b in re.findall(r'<button type="submit" class="step.*?</button>', html, re.S)}
    assert past == {"intake": True, "tapping": True, "survey": False, "boxed": False}

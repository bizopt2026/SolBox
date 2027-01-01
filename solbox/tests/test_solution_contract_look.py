"""솔루션·계약 상세의 새 모양 (2027-01-01): 단계 길로 바꾸기, 두 줄 소개, 접어 둔 까닭, 계약서를 부르는 말, 빈 값은 "확인 필요"."""
import re

from app import ontology
from app.models import Contract, Solution
from tests.test_next_step_screens import _blue, _strip, _text, world  # noqa: F401


def _sol(db, w, **kw):
    s = Solution(**{"name": "주차장 지붕", "stage": "tapping", "created_by_id": w["hana"].id, **kw})
    db.add(s)
    db.commit()
    return s


def _row(html, name):
    m = re.search(rf'data-row="{name}"><dt>.*?</dt><dd>(.*?)</dd>', html, re.S)
    return _text(m.group(1)) if m else None


def test_stage_path_moves_the_solution_and_the_side_stage_is_folded(db, world):
    s = _sol(db, world)
    html = world["me"].get(f"/solutions/{s.id}").text
    path = html.split('class="stage-path"')[1].split("</ol>")[0]
    assert re.findall(r'<li class="step[^"]*" data-stage="(\w+)"', path) == list(ontology.STAGE_FLOW) and 'aria-current="step"' in path and "<button" not in path
    assert all(f'aria-hidden="true">{short}</span>' in path for code, short in ontology.STAGE_SHORT.items() if short != ontology.STAGES[code])  # 휴대폰의 짧은 이름은 읽어 주지 않는다
    other = html.split('class="stage-other"')[1].split("</form>")[0]
    assert re.findall(r'name="stage" value="(\w+)"', other) == ["intake", "boxed", "hold"] and len(_blue(html)) == 1
    r = world["me"].post(f"/solutions/{s.id}/stage", data={"stage": "survey", "seen": "tapping"}, follow_redirects=False)
    db.refresh(s)
    assert r.status_code == 303 and s.stage == "survey"
    s.stage = "hold"
    db.commit()
    html = world["me"].get(f"/solutions/{s.id}").text
    assert "잠시 멈췄어요" in html and 'aria-current="step"' not in html.split('class="stage-path"')[1].split("</ol>")[0] and 'class="stage-next"' not in html


def test_a_long_introduction_is_folded_and_nothing_is_lost(db, world):
    s = _sol(db, world, summary="그늘에서 전기를", description="첫 줄\n둘째 줄\n셋째 줄 끝말", usage_direction="공영주차장", tags="태양광, 그늘")
    html = world["me"].get(f"/solutions/{s.id}").text
    about = html.split('id="about"')[1].split("</section>")[0]
    assert "그늘에서 전기를" in about and '<details class="about-more"><summary>' in about and "셋째 줄 끝말" in about
    assert _row(html, "usage_direction") == "공영주차장" and _row(html, "tags") == "태양광, 그늘" and _row(html, "applicable_types") is None
    assert "아직 입력하지 않은 항목: 분야, 파트너" in _text(html)
    s.description = "짧은 글"
    db.commit()
    assert "about-more" not in world["me"].get(f"/solutions/{s.id}").text


def test_contract_papers_are_called_by_their_turn_and_blanks_say_check(db, world):
    c = Contract(name="지붕 공급 계약", customer_id=world["customer"].id, status="reviewing", created_by_id=world["hana"].id, amount=1000, special_notes="공휴일 공사는 미리",
                 versions=[{"id": "a", "name": "1차안", "received_on": "2027-01-02", "reviews": []}, {"id": "b", "name": "2차안", "received_on": "2027-01-05", "reviews": []}])
    db.add(c)
    db.commit()
    html = world["me"].get(f"/contracts/{c.id}").text
    heads = [(bool(o), _text(h)) for o, h in re.findall(r'<details class="contract-version" id="v-\w+"( open)?>\s*<summary>(.*?)</summary>', html, re.S)]
    assert [o for o, _ in heads] == [True, False]  # 가장 새 것만 펴진다
    assert heads[0][1].startswith("두 번째 계약서 가장 새 계약서 2차안") and heads[1][1].startswith("첫 번째 계약서 1차안")
    assert _row(html, "period") == "확인 필요" and _row(html, "amount") != "확인 필요" and _row(html, "signed_on") is None  # 체결 전에는 계약일을 묻지 않는다
    assert "공휴일 공사는 미리" in html.split('id="more"')[1] and "공휴일" not in html.split('id="more"')[0]
    assert 'id="c-wait"' not in html and "버전" not in _text(html)
    c.status = "signed"
    db.commit()
    assert _row(world["me"].get(f"/contracts/{c.id}").text, "signed_on") == "확인 필요"

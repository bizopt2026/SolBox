"""파일 올리기와 올린 파일의 글 맞춤 (2027-01-01, 다섯 번째 채점): 저장한 건수, 저장한 기록으로 이어 주기, 한글 파일 미리 알리기, 정리한 카드의 내용,
최근 올린 파일의 이름. 이름은 모두 지어낸 것이다."""
import re

from app import intake as intake_lib
from app.models import Intake
from tests.conftest import form_from_page, ready_bundle, ready_intake
from tests.test_next_step_screens import world  # noqa: F401  (고정 장치)


def _band(page):
    return page.split('id="next-step"', 1)[1].split("</section>", 1)[0]


def _acts(*titles, **draft):
    return [{"draft": {"kind": "meeting", "date": "2026-11-17", "title": t, "discussion": ["설비 이야기"], "mentions": {}, **draft}, "raw_from": i, "files": [i], "reason": "회의"}
            for i, t in enumerate(titles, 1)]


def _saved(w, it, **more):
    form = {**form_from_page(w["me"], it), **more}
    assert w["me"].post(f"/intake/{it.id}/apply", data=form, follow_redirects=False).status_code == 303
    return w["me"].get(f"/intake/{it.id}").text


def test_what_was_left_out_is_counted(world, db, settings):
    it = ready_bundle(db, settings, [("가.txt", b"a"), ("나.txt", b"b"), ("다.txt", b"c")], "hana", activities=_acts("첫 회의", "둘째 회의", "셋째 회의"))
    page = _saved(world, it, skip_act2="1")
    band = _band(page)
    assert "3건 가운데 2건을 저장했어요" in band and "모두 저장했어요" not in page
    assert "나머지 1건은 저장하지 않았어요. 기록이 되지 않은 파일이 1개 있어요." in band
    assert f'href="#saved">저장한 기록 보기</a>' in band and 'id="saved"' in page  # 저장한 기록으로 가라고 권한다


def test_everything_saved_says_so_and_opens_the_record(world, db, settings):
    it = ready_bundle(db, settings, [("가.txt", b"a")], "hana", activities=_acts("첫 회의"))
    band = _band(_saved(world, it))
    assert "1건을 저장했어요" in band and "가운데" not in band and "저장하지 않았어요" not in band
    assert re.search(r'class="button primary" href="/activities/\d+">저장한 기록 보기</a>', band)


def test_a_new_solution_is_offered_first_and_the_rest_is_still_told(world, db, settings):
    it, _, _ = ready_intake(db, settings, "hana")
    band = _band(_saved(world, it, skip_act1="1"))
    assert "솔루션을 등록했어요" in band and "나머지 1건은 저장하지 않았어요." in band


def test_old_bundles_without_a_count_keep_their_words(world, db, settings):
    it = ready_bundle(db, settings, [("가.txt", b"a")], "hana", activities=_acts("첫 회의"))
    _saved(world, it)
    db.expire_all()
    it = db.get(Intake, it.id)
    it.plan = {k: v for k, v in it.plan.items() if k != "outcome"}
    db.commit()
    assert "모두 저장했어요" in _band(world["me"].get(f"/intake/{it.id}").text)


def test_hangul_files_are_told_before_uploading(world):
    page = world["me"].get("/intake/new").text
    assert intake_lib.HANGUL_ADVICE in page and 'data-unread=".hwp,.hwpx"' in page


def test_hangul_only_bundle_says_how_to_change_it(world, db, worker_on):
    r = world["me"].post("/intake", files=[("files", ("안내문.hwp", b"HWP Document File"))], follow_redirects=True)
    it = db.query(Intake).one()
    assert it.status == "failed" and [f.read_status for f in it.files] == ["unsupported"]
    band = _band(r.text)
    assert "파일을 바꿔서 다시 올려요" in band and intake_lib.HANGUL_ADVICE in band and 'href="/intake/new">다시 올리기</a>' in band
    assert r.text.count('class="primary"') == 0 and ">다시 정리</button>" in r.text  # 또 실패할 버튼은 파랗지 않다


def test_a_card_shows_what_will_be_saved(world, db, settings):
    acts = _acts("첫 회의", follow_ups=[{"task": "견적 보내기", "owner": "김하나", "due": "2026-11-20"}], demand_signals=[{"customer": "가나시", "content": "그늘막이 필요해요"}])
    it = ready_bundle(db, settings, [("가.txt", b"a")], "hana", activities=acts)
    folded = world["me"].get(f"/intake/{it.id}").text.split('id="item-act1"', 1)[1].split('<details class="plan-edit"', 1)[0]
    assert "할 일 1</p>" in folded and "<li>견적 보내기 · 김하나 · 26.11.20</li>" in folded
    assert "고객 니즈 1</p>" in folded and "<li>그늘막이 필요해요 · 가나시</li>" in folded


def test_recent_uploads_show_the_file_name(world, db, settings):
    ready_bundle(db, settings, [("주차장 안내.txt", b"a"), ("단가표.txt", b"b")], "hana")
    assert "<b>주차장 안내.txt 외 1개</b>" in world["me"].get("/intake/new").text

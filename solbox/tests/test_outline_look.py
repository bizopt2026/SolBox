"""구성안·PPT 화면의 새 모양 (2027-01-01, app/outline_view.py): 확인하는 법 한 줄, 근거 없는 말 표시, 되돌리기, 작은 그림, 예전 양식. 이름은 모두 지어낸 것이다."""
import re
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from html import unescape
from types import SimpleNamespace

import pytest

from app import checks, ontology, outline_view, slide_edit, slide_match, slide_text
from app.models import Activity, Opportunity, Team, User
from app.proposals import OUTLINE_STANDARD, deck_is_stale, deck_rev
from tests.conftest import outlined_proposal
from tests.test_next_step_screens import _blue, _strip


def _now(db, p, marks=None, sources=None):
    """지금 양식의 구성안으로 바꾸고 확인할 곳을 단다."""
    slides = [{**s, "section": "제안", "needs_check": (marks or {}).get(i, []), "checked": [], "sources": (sources or {}).get(i, s.get("sources") or [])} for i, s in enumerate(p.outline["slides"])]
    p.outline = {**p.outline, "slides": slides, "sections": [{"name": "제안", "summary": ""}], "made": {"standard": OUTLINE_STANDARD}}
    db.commit()
    return p


def _hows(html):
    """확인할 곳의 아래 글들."""
    return [re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", x))).strip() for x in re.findall(r'<small class="check-how[^"]*">(.*?)</small>', html, re.S)]


def _spots(html, i):
    """`i` 장의 확인할 곳들: [(굵은 글, [버튼 …])]."""
    card = html.split(f'id="slide-{i}"')[1].split('<div class="slide-foot">')[0]
    text = lambda x: re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", x))).strip()  # noqa: E731
    rows = re.findall(r'<li class="(?:open|done)">(.*?)</li>', card, re.S)
    return [(text(re.search(r'<(?:p class="spot-head"|b class="spot-ok")[^>]*>(.*?)</(?:p|b)>', r, re.S)[1]), [text(x) for x in re.findall(r"<(?:button|summary|a class=\"button\")[^>]*>(.*?)</(?:button|summary|a)>", r, re.S) if text(x) != "저장"]) for r in rows]


def _press(client, p, i, n, act, value="", rev=None):
    """화면의 그 칸을 눌러 보낸다."""
    html = client.get(f"/proposals/{p.id}/outline?open={i}").text.split(f'id="slide-{i}"')[1]
    forms = [dict(re.findall(r'name="([^"]+)" value="([^"]*)"', f)) for f in re.findall(r'<form method="post" action="[^"]+/spot"[^>]*>(.*?)</form>', html, re.S)]
    data = next(f for f in forms if f["item"] == str(n) and f["act"] == act)
    return client.post(f"/proposals/{p.id}/outline/slides/{i}/spot", data={**{k: unescape(v) for k, v in data.items()}, **({"value": value} if value else {}), **({"rev": rev} if rev else {})})


@pytest.mark.parametrize("sentence, what", [("임대료는 월 120만 원이에요", "금액"), ("절감률이 18%예요", "숫자"), ("주차장 32면이에요", "숫자"), ("3월에 설치를 시작해요", "날짜"), ("그늘막이 먼저 필요해요", "내용"), ("2027년에 다시 봐요", "내용")])
def test_what_the_record_holds_is_named(sentence, what):
    assert slide_match.claim(sentence).what == what


@pytest.mark.parametrize("sentence, record, held", [
    ("전기료가 3년 사이 28% 올랐어요", "작년보다 전기료가 28% 늘었다고 함", True), ("전기료가 3년 사이 28% 올랐어요", "직원이 28명", False), ("전기료가 3년 사이 28% 올랐어요", "전기료가 많이 올랐다고 함", False),
    ("공사비는 1억 2천만 원이에요", "공사비 1.2억 원 이하로 부탁", True), ("공사비는 1억 2천만 원이에요", "공사비 1억 3천만 원", False), ("한 해 41만 kWh, 요금 6,900만 원", "한 해 요금이 6,900만 원", False),  # 숫자 하나만 있는 자료는 권하지 않는다
    ("3월에 설치를 시작해요", "설치는 3월 10일부터", True), ("3월에 설치를 시작해요", "설치 시작일 2027-03-10", True), ("3월에 설치를 시작해요", "설치는 4월부터", False), ("3월에 설치를 시작해요", "3월에 다시 통화", False),
    ("주차장에 그늘막이 먼저 필요해요", "주차장 그늘막 민원이 많음", True), ("주차장에 그늘막이 먼저 필요해요", "주차장 도면을 받음", False), ("버스 승강장이 8곳이에요", "버스 승강장 8곳을 봄", True), ("버스 승강장이 8곳이에요", "버스 승강장 5곳을 봄", False), ("총 금액 2억 원", "예상 금액 2억 원", True), ("총 금액 2억 원", "예상 금액 3억 원", False), ("공사비는 1.2억 원", "공사비 12,000만 원", True)])
def test_a_record_is_offered_only_when_it_really_says_so(sentence, record, held):
    assert slide_match.holds(f"첫 줄\n{record}", slide_match.claim(sentence)) is held


def _guide(sources=(), texts=None):
    """자료의 글을 지어낸 것으로 바꾼 Guide. `texts` = {경로나 주소: 글}."""
    table = {f"k{i}": d for i, d in enumerate(sources)}
    g = outline_view.Guide(None, None, SimpleNamespace(solutions=[], customer_id=None, opportunity_id=None), table.__getitem__)
    g.records._more = []
    g.records._texts = {k: "" for k in table} | (texts or {})
    return lambda text, slide=None: g.line(text, slide or {"title": "가상 장", "kind": "bullets", "bullets": [slide_text.body(text), "다른 글"]}, list(table))


def test_the_line_says_where_the_sentence_came_from():
    one = {"label": "아주 긴 이름의 가상 주차장 요금표.pdf (가상 태양광)", "url": "/solutions/1"}
    two = {"label": "전력 사용량 조사 · 11월 2일", "url": "/activities/3"}
    line = _guide([two, one], {"k1": "임대료 월 120만 원"})("임대료 월 120만 원")
    assert (line.head, line.text, line.url, line.warn) == ('"임대료 월 120만 원"', "아주 긴 이름의 가상 주차장 요금표.…에 같은 금액이 있어요. 열어서 맞는지 보세요", "/solutions/1", False) and line.cut and line.edit == "임대료 월 120만 원"
    lost = _guide([one, two])("절감률 18%")  # 그 말이 없는 자료는 이름이 적혀 있거나 하나뿐이어도 권하지 않는다
    assert (lost.text, lost.url, lost.warn) == (outline_view.not_found(True), "", True)
    assert _guide([one])(checks.source_unverified("solutions/99.md")).text == outline_view.ASK_WHOLE == _guide([one])(checks.NO_EVIDENCE_NOTE).text
    assert _guide([one])(checks.WEB_RESEARCH_CHECK).text == "아주 긴 이름의 가상 주차장 요금표.…의 원문을 열어 이 장의 내용과 같은지 보세요"


PLAN = {"title": "봄에 끝내요", "kind": "steps", "variant": "steps_evidence", "key_message": "3월에 설치를 시작해요", "steps": [{"name": "준비", "detail": "땅과 전기를 살펴요", "tasks": ["현장 보기"], "output": "도면"}],
        "kpis": [{"value": "1,200", "unit": "만 원", "label": "한 해 아끼는 돈", "note": ""}], "right": ["차를 120대 세워요"]}


@pytest.mark.parametrize("text, sentence, at", [
    ("설치 일정", "3월에 설치를 시작해요", "3월에 설치를 시작해요"), ("설치 일정 확인 필요", "3월에 설치를 시작해요", "3월에 설치를 시작해요"), ("전기 사용이 맞는지 확인", "준비: 땅과 전기를 살펴요", "땅과 전기를 살펴요"),
    (checks.number_unverified(["1200"]), "한 해 아끼는 돈 1,200만 원", "1,200만 원"), (checks.number_unverified(["120"]), "차를 120대 세워요", "차를 120대 세워요"), (checks.no_evidence("차를 120대 세워요"), "차를 120대 세워요", "차를 120대 세워요")])
def test_the_word_to_check_is_shown_as_the_sentence_that_holds_it(text, sentence, at):
    spot = slide_text.find(PLAN, text)
    assert (spot.kind, spot.text, spot.at) == (slide_text.FOUND, sentence, at)


@pytest.mark.parametrize("text, head, label", [
    ("지원금 신청 자격", "지원금 신청 자격이 비어 있어요", "지원금 신청 자격 적기"), ("유지보수 일정 확인 필요", "유지보수 일정이 비어 있어요", "유지보수 일정 적기"), ("설비 금액 미정", "설비 금액이 비어 있어요", "설비 금액 적기"), ("보증 기간을 작성할 것", "보증 기간이 비어 있어요", "보증 기간 적기"),
    ("옥상에 올릴 수 있나요?", '"옥상에 올릴 수 있나요?"의 답이 비어 있어요', "답 적기"), ("핵심 수치가 많아 앞의 4개만 담았어요. 빠진 수치: 면적 30㎡", "빠진 것: 면적 30㎡", "빠진 것 적기")])
def test_a_word_that_is_not_on_the_slide_is_an_empty_place(text, head, label):
    line = _guide()(text, PLAN)
    assert (line.shape, line.head, line.label, line.text, line.cut, line.edit) == (outline_view.BLANK, head, label, outline_view.CAN_BE_BLANK, False, "") and line.done == "비워 뒀어요"


def test_a_number_that_was_fixed_away_says_so():
    line = _guide()(checks.number_unverified(["777"]), PLAN)
    assert (line.shape, line.text, line.edit, line.cut) == (outline_view.GONE, outline_view.GONE_SAY, None, False)


def test_a_long_sentence_is_cut_around_the_word():
    long = "가나시 공영주차장은 낮에도 불을 켜 두어 해마다 전기료가 늘고 있고 그늘이 없어 여름 민원이 많으며 설치 공사는 3월에 시작해요"
    spot = slide_text.find({"title": "가", "bullets": [long]}, "설치 일정")
    assert "설치 공사는 3월에" in spot.text and spot.text.startswith("…") and len(spot.text) <= slide_text.QUOTE_MAX + 2 and spot.at == long


def test_every_text_on_an_open_slide_has_a_place(user_client, db, settings):
    """`slide_text.units` 와 화면의 틀(`_slide_content.html`)이 같은 칸을 말하는가: 자리가 있다고 한 글은 모두 그 글로 그려진다."""
    from app.proposals import display_title
    p = _now(db, outlined_proposal(db, settings))
    template = user_client.app.state.templates.env.get_template("proposals/_slide_content.html")
    for s in [*p.outline["slides"], PLAN, {"title": "표", "kind": "table", "columns": ["가", "나"], "rows": [["다", "라 1"], ["마", "바 2"]]},
              {"title": "도식", "kind": "diagram", "diagram_type": "timeline", "nodes": [{"label": "봄", "detail": "준비해요", "group": ""}], "note": "덧붙임"},
              {"title": "그래프", "kind": "chart", "chart_type": "bar", "unit": "원", "categories": ["가", "나"], "series": [{"name": "값", "values": [1, 20]}]}]:
        drawn = []
        template.render(s=s, m=lambda x: drawn.append(str(x)) or x, ont=ontology)
        missing = {at for _, at in slide_text.units(s) if at} - set(drawn)
        assert not missing, (s.get("kind"), missing)
    assert display_title(p)


def test_see_text_goes_to_the_place(user_client, db, settings):
    p = _now(db, outlined_proposal(db, settings), {1: ["전력비 증가가 맞는지 확인"]})
    card = user_client.get(f"/proposals/{p.id}/outline?open=1").text.split('id="slide-1"')[1].split('id="slide-2"')[0]
    at = re.search(r'<a class="see-text" href="#([^"]+)">이 장에서 보기</a>', card)[1]
    assert card.count(f'id="{at}"') == 1 and "전력비 증가" in card.split(f'id="{at}">')[1][:40]
    assert '<small class="check-note">전력비 증가가 맞는지 확인</small>' in card  # 사람이 답할 물음은 남긴다


def test_a_source_the_viewer_cannot_open_is_never_named():
    shut, plain = {"label": "나 팀 활동 기록 · 볼 수 없음", "url": None, "restricted": True}, {"label": "customers/9.md", "url": None}
    for hidden in (shut, plain):
        g = _guide([hidden], {"k0": "절감률 18%"})
        assert g("절감률 18%").text == outline_view.not_found(True) and g(checks.WEB_RESEARCH_CHECK).text == outline_view.ASK_WHOLE


def test_other_teams_records_stay_out_of_the_line(user_client, db, settings):
    p = outlined_proposal(db, settings)
    mine = db.query(User).filter_by(role="user").first()
    a, b = Team(name="가 팀"), Team(name="나 팀")
    db.add_all([a, b])
    db.flush()
    mine.team_id = a.id
    other = User(username="other1", name="다른 사람", password_hash="x", role="user", team_id=b.id)
    db.add(other)
    db.flush()
    o = Opportunity(name="숨은 기회", customer_id=p.customer_id, owner_user_id=other.id, amount=200_000_000)
    act = Activity(title="숨은 방문", raw_text="담당 부서 이름은 시설 관리과. 절감률은 18%라고 함", date=date(2026, 12, 30), team_id=b.id, created_by_id=other.id)
    act.customers = [p.customer]
    db.add_all([o, act])
    db.flush()
    p.opportunity_id = o.id
    texts = {1: "총 금액 2억 원", 2: "담당 부서 이름", 3: "절감률 18%"}
    _now(db, p, {i: [t] for i, t in texts.items()}, {1: [], 2: [], 3: [f"activities/2026/{act.id}.md"]})
    p.outline = {**p.outline, "slides": [{**s, "key_message": texts.get(i, s.get("key_message"))} for i, s in enumerate(p.outline["slides"])]}
    db.commit()
    url = f"/proposals/{p.id}/outline"
    html = user_client.get(url).text
    assert _hows(html) == [outline_view.not_found(True)] * 3 and "숨은 기회" not in html and "숨은 방문" not in html and f"/opportunities/{o.id}" not in html
    other.team_id = a.id  # 같은 팀이 되면 보인다
    act.team_id = a.id
    db.commit()
    assert _hows(user_client.get(url).text) == ["숨은 기회에 같은 금액이 있어요. 열어서 맞는지 보세요", "숨은 방문에 같은 내용이 있어요. 열어서 맞는지 보세요", "숨은 방문에 같은 숫자가 있어요. 열어서 맞는지 보세요"]
    o.amount = 300_000_000  # 금액이 다르면 권하지 않는다: 영업기회의 예상 금액을 늘 대지 않는다
    act.review_state = "pending"  # 아직 확인하지 않은 회의록도
    db.commit()
    assert _hows(user_client.get(url).text) == [outline_view.not_found(True)] * 3


def test_unsupported_words_are_marked_in_the_text_too():
    mark = outline_view.Marker([checks.number_unverified(["28", "3000"]), checks.no_evidence("해마다 늘어요"), "담당 부서 이름"])
    out = str(mark("3년 사이 28% 올라 3,000만 원, 128%와 28.5는 그대로. <b>해마다 늘어요</b> 담당 부서 이름"))
    assert re.findall(r'<span class="unsourced">([^<]*)</span> <b class="no-src">근거 없음</b>', out) == ["28%", "3,000만 원", "해마다 늘어요"]
    assert "&lt;b&gt;" in out and "<b>해마다" not in out
    assert str(outline_view.Marker(["담당 부서 이름"])("담당 부서 이름 <i>")) == "담당 부서 이름 &lt;i&gt;"
    assert str(outline_view.Marker([checks.NO_EVIDENCE])("글")) == "글" and str(mark(None)) == ""


def test_marks_go_away_once_checked(user_client, db, settings):
    p = _now(db, outlined_proposal(db, settings), {1: [checks.no_evidence("전력비 증가")]})
    url = f"/proposals/{p.id}/outline"
    card = lambda: user_client.get(url).text.split('id="slide-1"')[1].split('id="slide-2"')[0]  # noqa: E731
    assert card().count("근거 없음</b>") == 2 and '<span class="unsourced">전력비 증가</span>' in card()  # 장의 글과 확인할 곳
    user_client.post(f"{url}/slides/1/check", data={"item": "0", "text": checks.no_evidence("전력비 증가"), "done": "1"})
    assert "근거 없음" not in card() and "맞다고 확인했어요" in card() and ">되돌리기</button>" in card()


def _undo(client, html):
    form = re.search(r'<div class="just-done".*?<form method="post" action="([^"]+)"[^>]*>(.*?)</form>', html, re.S)
    return client.post(form.group(1), data=dict(re.findall(r'name="([^"]+)" value="([^"]*)"', form.group(2))))


def test_what_was_done_can_be_undone_in_place(user_client, db, settings):
    p = _now(db, outlined_proposal(db, settings), {1: ["가", "나"], 3: ["다"]})
    url = f"/proposals/{p.id}/outline"
    r = user_client.post(f"{url}/slides/1/check", data={"item": "0", "text": "가", "done": "1"})
    assert "just-done" not in r.text and _spots(r.text, 1)[-1] == ("맞다고 확인했어요", ["되돌리기"])  # 장이 펴져 있으면 그 줄에
    r = user_client.post(f"{url}/slides/1/check", data={"item": "1", "text": "나", "done": "1"})
    assert r.text.count("2장을 다 봤어요") == 1 and 'id="slide-3" data-remaining="1" open' in r.text  # 접힌 장 밑에, 다음 장은 저절로 열린다
    _undo(user_client, r.text)
    db.refresh(p)
    assert p.outline["slides"][1]["checked"] == ["가"]
    order = [s["title"] for s in p.outline["slides"]]
    r = user_client.post(f"{url}/slides/3/move", data={"dir": "up"})
    assert "3번째로 옮겼어요" in r.text
    _undo(user_client, r.text)
    db.refresh(p)
    assert [s["title"] for s in p.outline["slides"]] == order


@pytest.mark.parametrize("did", ["1.0.20990101000000000000", "1.cut.20200101", "1.up.가", "1.x.20200101000000000000", "99.cut.20200101000000000000", "1.0", "1.cut", "1.fix", "99.0", "x", "1.", "1.9", "-1.0", "²·0", "0.up", "1.<b>"])
def test_a_made_up_address_says_nothing(user_client, db, settings, did):
    p = _now(db, outlined_proposal(db, settings), {1: ["가"]})
    r = user_client.get(f"/proposals/{p.id}/outline", params={"did": did})
    assert r.status_code == 200 and "just-done" not in r.text


def test_making_with_places_left_asks_first(user_client, db, settings):
    p = _now(db, outlined_proposal(db, settings), {1: ["가", "나"], 3: ["다"]})
    for tail in ("", "/outline"):
        strip = _strip(user_client.get(f"/proposals/{p.id}{tail}").text)
        assert 'data-confirm="확인 안 한 3곳이 PPT에 들어가요. 그래도 만들까요?" data-ok="남겨 두고 PPT 만들기"' in strip
        assert ">3곳 가운데 0곳을 봤어요<" in strip and ">남은 3곳을 봐요<" in strip and (">남은 곳 보기<" in strip) == (not tail) and not re.search(r"\d장", strip)  # 세는 말은 "곳" 하나
    assert user_client.post(f"/proposals/{p.id}/deck").status_code == 200  # 막지는 않는다


def test_an_old_form_outline_is_asked_to_be_made_again_first(user_client, db, settings, worker_on):
    p = outlined_proposal(db, settings)  # 섹션과 모양이 없는 예전 양식
    for tail in ("", "/outline"):
        html = user_client.get(f"/proposals/{p.id}{tail}").text
        assert len(_blue(html)) == 1 and re.search(r'class="button primary"[^>]*>구성안 다시 만들기<', _strip(html)) and "되돌릴" not in _strip(html)
        assert "구성안을 다시 만들어요<" in _strip(html) and "확인하기" in _strip(html) and not _hows(html)
    _now(db, p, {2: ["절감률 수치"]})
    html = user_client.get(f"/proposals/{p.id}/outline").text
    assert "남은 1곳을 봐요<" in _strip(html) and len(_hows(html)) == 1


def test_every_kind_of_slide_has_its_own_picture(app):
    macro = app.state.templates.env.get_template("proposals/_slide_pic.html").module.slide_pic
    shapes = [{"kind": k} for k in ontology.SLIDE_KINDS] + [{"kind": k, "variant": v} for k, names in ontology.SLIDE_VARIANTS.items() for v in names if v]
    shapes += [{"kind": "diagram", "diagram_type": d} for d in ontology.DIAGRAM_TYPES] + [{"kind": "chart", "chart_type": c} for c in ontology.CHART_TYPES] + [{"kind": "처음 보는 종류"}, {}]
    seen = {}
    for s in shapes:
        svg = str(macro(s)).strip()
        root = ET.fromstring(svg)  # 바른 그림인가
        assert root.attrib["aria-hidden"] == "true" and len(root) >= 4 and not "".join(root.itertext()).strip(), s  # 글은 넣지 않는다
        assert not re.search(r"#[0-9a-fA-F]{3,6}|fill=|style=|href", svg), s  # 색은 토큰으로만, 바깥 그림 없음
        seen.setdefault(svg, []).append(s)
    assert len(seen) >= 20


def test_the_ppt_screen_shows_files_and_pictures(user_client, db, settings):
    p = _now(db, outlined_proposal(db, settings))
    user_client.post(f"/proposals/{p.id}/deck")
    html = user_client.get(f"/proposals/{p.id}").text
    assert html.count('class="slide-pic"') == 8 and "8장 미리 보기" in html and _blue(html) == [("a", f"/proposals/{p.id}/deck")]
    files = html.split('id="deck"')[1].split("</section>")[0]
    assert "고객에게 보내지 마세요." in files and "version=internal" in files and "<details" not in files
    more = html.split('id="more"')[1]
    assert "PPT 다시 만들기</button>" in more and "구성안 다시 만들기" in more and 'id="h-linked"' in more and "open" not in more.split(">")[0]
    for key in ("target", "directions", "chat"):  # 지난 단계는 접은 줄로
        assert re.search(rf'<details class="card section" id="{key}"(?: data-rebuild)? data-step', html)


def test_fix_this_word_opens_the_form(user_client, db, settings):
    p = _now(db, outlined_proposal(db, settings), {1: [checks.NO_EVIDENCE_NOTE]}, {1: []})
    html = user_client.get(f"/proposals/{p.id}/outline").text
    link = re.search(r'<a class="button" href="([^"]+)" data-edit-slide[^>]*>고치기</a>', html).group(1).replace("&amp;", "&")
    opened = user_client.get(link).text
    assert opened.count('<details class="slide-edit" open>') == 1 and '<details class="slide-edit" open>' not in html and f'id="{link.split("#")[1]}"' in opened


def test_only_the_left_slides_button_waits_for_something_left(user_client, db, settings):
    """남은 곳이 없을 때 누르면 모든 장이 숨는다: 버튼과 그 글은 숨긴 채로 보내고, app.js 가 남은 장이 있을 때만 보인다."""
    from pathlib import Path
    p = _now(db, outlined_proposal(db, settings), {1: ["가"]})
    html = user_client.get(f"/proposals/{p.id}/outline").text
    assert '<button type="button" class="small remaining-toggle" aria-pressed="false" hidden>' in html and '<span class="remaining-word" hidden>남은 장만 보기 · </span>' in html
    js = (Path(outline_view.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
    assert "n.hidden = !left" in js and js.count("syncRemaining();") == 2  # 화면을 열 때와 확인한 뒤


@pytest.mark.parametrize("number, text, marked", [
    ("1.2", "장비는 1억 2천만 원이에요", "1억 2천만 원"), ("7000", "공사비 7천만 원", "7천만 원"), ("35000", "한 달 3만 5천 원", "3만 5천 원"), ("1.23", "모두 1억 2,300만 원", "1억 2,300만 원"), ("1234.5", "모두 1,234억 5천만 원이 들어요", "1,234억 5천만 원"),
    ("1.2", "장비는 1억\u00a02천만\u00a0원이에요", "1억\u00a02천만\u00a0원"), ("1.2", "장비는 1.2억 원이에요", "1.2억 원"), ("1.5", "효율 1.50배", "1.50배"), ("2", "장비는 1억 2천만 원이고 차는 2대", "2대"), ("3000", "월 3,000만 원", "3,000만 원")])
def test_an_amount_written_as_spoken_is_still_marked(number, text, marked):
    """숫자 확인은 금액을 숫자 하나로 바꾸어 적는다(`money.one_number`): 글에는 읽는 대로 적혀 있어도 그 자리에 "근거 없음" 이 붙고, 같은 글을 찾아 보인다."""
    note = checks.number_unverified([number])
    assert re.findall(r'<span class="unsourced">([^<]*)</span>', str(outline_view.Marker([note])(text))) == [marked]
    spot = slide_text.find({"title": "가", "kind": "bullets", "bullets": ["다른 글", text]}, note)
    assert (spot.kind, spot.text, spot.at) == (slide_text.FOUND, text, text)


def test_the_numbers_the_check_writes_are_always_found(tmp_path):
    """숫자 확인이 실제로 적는 글(`unverified_numbers`)로: 어떤 꼴의 금액이든 적힌 숫자마다 표시가 하나씩 붙는다."""
    from app import money
    from app.proposals import unverified_numbers
    (tmp_path / "customers").mkdir()
    (tmp_path / "customers" / "1.md").write_text("숫자가 없는 글", encoding="utf-8")
    for value in (350_000_000, 120_000_000, 70_000_000, 25_000_000, 123_450_000_000, 105_000_000):
        text = f"사업비는 {money.format_amount(value)}이에요"
        numbers = unverified_numbers([text], tmp_path, ["customers/1.md"])
        out = str(outline_view.Marker([checks.number_unverified(numbers)])(text))
        assert numbers and out.count("근거 없음") == len(numbers), (text, numbers, out)
        assert re.sub(r"<[^>]+>| 근거 없음", "", out.replace(' <b class="no-src">근거 없음</b>', "")) == text


def test_a_mixed_price_written_as_spoken_is_marked_too():
    note = checks.price_mixed("1.2", ["1.1", "1.3"])
    out = str(outline_view.Marker([note])("장비 1억 2천만 원"))
    assert '<span class="unsourced">1억 2천만 원</span>' in out
    long = "가나시 공영주차장의 낮은 층과 높은 층에 모두 새 장비를 놓고 전기 공사까지 마치는 데 드는 돈은 1억 2천만 원이에요"
    assert "1억 2천만 원" in slide_text.find({"title": "가", "bullets": [long]}, checks.number_unverified(["1.2"])).text  # 긴 글도 그 금액 앞뒤를 보인다


# ---- 버튼이 곧 답 (모양 규칙 7-10 가) ----

def _answers(db, settings):
    p = _now(db, outlined_proposal(db, settings), {1: [checks.number_unverified(["28"]), "설치 일정"], 2: [checks.NO_EVIDENCE_NOTE]})
    slides = [dict(s) for s in p.outline["slides"]]
    slides[1].update(kind="bullets", bullets=["전기료가 3년 사이 28% 올랐어요", "낮에도 불을 켜요", "그늘이 없어요"], icons=["zap", "sun", "tree"], key_message="")
    p.outline = {**p.outline, "slides": slides}
    db.commit()
    return p


def test_the_buttons_are_the_answers(user_client, db, settings):
    p = _answers(db, settings)
    html = user_client.get(f"/proposals/{p.id}/outline").text
    assert _spots(html, 1) == [('"전기료가 3년 사이 28% 올랐어요" 근거 없음', ["맞아요", "고치기", "이 문장 빼기"]), ("설치 일정이 비어 있어요", ["설치 일정 적기", "비워 두고 넘어가기"])]
    assert _spots(html, 2) == [(f"{checks.NO_EVIDENCE_NOTE} 근거 없음", ["맞아요", "고치기"])]
    for gone in (">확인함<", "모두 확인했어요", ">글 보기<", 'class="tick"', ">확인하기<"):
        assert gone not in html
    assert not _blue(html) and ">남겨 두고 PPT 만들기<" in _strip(html)  # 확인할 곳이 펴져 있으면 큰 버튼을 두지 않는다
    closed = user_client.get(f"/proposals/{p.id}/outline?open=4").text
    assert [b[1] for b in _blue(closed)] and ">남은 곳 보기<" in _strip(closed)


def test_cutting_a_sentence_can_be_undone(user_client, db, settings):
    p = _answers(db, settings)
    before = [dict(s) for s in p.outline["slides"]]
    html = _press(user_client, p, 1, 0, "cut").text
    db.refresh(p)
    s = p.outline["slides"][1]
    assert s["bullets"] == ["낮에도 불을 켜요", "그늘이 없어요"] and s["icons"] == ["sun", "tree"] and s["needs_check"] == ["설치 일정"]
    assert ">뺐어요<" in html and ">3곳 가운데 1곳을 봤어요<" in _strip(html)  # 뺀 곳도 본 것으로 센다
    assert "just-done" not in user_client.get(f"/proposals/{p.id}/outline").text  # 다시 열면 없다
    html = _undo(user_client, html).text
    db.refresh(p)
    assert p.outline["slides"] == before and "되돌렸어요." in html


def test_undo_never_covers_what_someone_saved_after(user_client, db, settings):
    p = _answers(db, settings)
    html = _press(user_client, p, 1, 0, "cut").text
    other = _press(user_client, p, 1, 0, "add", "3월 10일")  # 그사이 다른 사람이 같은 장을 고쳤다
    assert ">적었어요. 2장을 다 봤어요<" in other.text
    late = _undo(user_client, html)
    db.refresh(p)
    assert "그사이 구성안이 바뀌어 되돌릴 수 없어요" in late.text and "설치 일정: 3월 10일" in p.outline["slides"][1]["bullets"]


def test_a_slide_changed_meanwhile_is_not_written_over(user_client, db, settings):
    p = _answers(db, settings)
    r = _press(user_client, p, 1, 0, "fix", "전기료가 해마다 올라요", rev="old.old")
    db.refresh(p)
    assert r.status_code == 409 and "그사이 이 장이 바뀌어 저장하지 않았어요" in r.text and '적은 글: "전기료가 해마다 올라요"' in unescape(r.text) and "28%" in p.outline["slides"][1]["bullets"][0]
    assert _press(user_client, p, 1, 0, "cut", rev="old.old").status_code == 409


def test_fixing_a_sentence_in_place(user_client, db, settings):
    p = _answers(db, settings)
    html = _press(user_client, p, 1, 0, "fix", "전기료가\n해마다 올라요").text
    db.refresh(p)
    s = p.outline["slides"][1]
    assert s["bullets"][0] == "전기료가 해마다 올라요" and s["needs_check"] == ["설치 일정"] and ">고쳤어요<" in html
    assert "적은 글이 없어요" in _press(user_client, p, 1, 0, "add", " ").text


def test_an_empty_place_can_be_written_or_left(user_client, db, settings):
    p = _answers(db, settings)
    url = f"/proposals/{p.id}/outline"
    user_client.post(f"{url}/slides/1/check", data={"item": "1", "text": "설치 일정", "done": "1"})
    assert _spots(user_client.get(f"{url}?open=1").text, 1)[-1] == ("비워 뒀어요", ["되돌리기"])
    _press(user_client, p, 1, 0, "cut")
    html = user_client.post(f"{url}/slides/2/check", data={"item": "0", "text": checks.NO_EVIDENCE_NOTE, "done": "1"}).text
    strip = _strip(html)
    assert ">3곳을 모두 봤어요 · 비워 둔 곳 1 · 고치거나 뺀 곳 1<" in strip and ">비워 둔 곳 보기<" in strip and [b[0] for b in _blue(html)] and "3장을 다 봤어요" in html
    assert "3곳을 모두 봤어요 · 비워 둔 곳 1" in _strip(user_client.get(f"/proposals/{p.id}").text)
    user_client.post(f"/proposals/{p.id}/deck")
    assert "3곳을 모두 봤어요 · 비워 둔 곳 1" in _strip(user_client.get(f"/proposals/{p.id}").text)  # PPT 가 나온 뒤에도


@pytest.mark.parametrize("slide, name, value, key, want", [
    ({"kind": "bullets", "bullets": ["가"]}, "설치 일정", "3월 10일", "bullets", ["가", "설치 일정: 3월 10일"]), ({"kind": "bullets", "bullets": list("가나다라마바"), "subtitle": "앞말"}, "설치 일정", "설치 일정은 3월이에요", "subtitle", "앞말 · 설치 일정은 3월이에요"),
    ({"kind": "chart", "note": ""}, "", "올해 기준이에요", "note", "올해 기준이에요"), ({"kind": "steps"}, "보증 기간", "2년", "subtitle", "보증 기간: 2년"), ({"kind": "closing", "bullets": []}, "담당", "시설과", "bullets", ["담당: 시설과"])])
def test_what_is_written_goes_where_that_slide_shows_it(slide, name, value, key, want):
    new = slide_edit.add(slide, name, value)
    assert new[key] == want and slide.get(key) != want
    assert slide_text.find({"title": "장", **new}, name or value).kind == slide_text.FOUND


@pytest.mark.parametrize("slide, at, can", [
    ({"kind": "bullets", "bullets": ["가요", "나요"]}, "가요", True), ({"kind": "bullets", "bullets": ["가요"]}, "가요", False), ({"kind": "bullets", "bullets": ["가요. 나요."]}, "가요. 나요.", True), ({"kind": "table", "rows": [["가", "가요"]]}, "가요", False),
    ({"kind": "steps", "steps": [{"name": "준비", "detail": "가요", "output": "나요"}]}, "가요", False), ({"kind": "steps", "steps": [{"name": "준비", "detail": "가요", "output": "나요"}]}, "나요", True), ({"kind": "diagram", "nodes": [{"label": "가요", "detail": ""}]}, "가요", False),
    ({"kind": "two_column", "left": ["가요", "나요"]}, "가요", True), ({"kind": "two_column", "variant": "risk_cards", "left": ["가요", "나요"]}, "가요", False), ({"kind": "diagram", "diagram_type": "before_after", "left": ["가요", "나요"]}, "가요", False), ({"kind": "kpi", "key_message": "가요"}, "가요", True)])
def test_cutting_is_offered_only_where_nothing_is_left_hanging(slide, at, can):
    place = slide_edit.find(slide, at, at.split(" ")[0])
    assert slide_edit.can_cut(slide, *place) is can
    if can:
        assert at.split(" ")[0] not in str(slide_edit.cut(slide, *place))


def test_numbers_and_charts_go_to_the_whole_form():
    for slide in ({"kind": "kpi", "title": "장", "kpis": [{"value": "28", "unit": "%", "label": "인상률", "note": ""}]}, {"kind": "chart", "title": "장", "categories": ["올해"], "series": [{"name": "값", "values": [28]}]}):
        line = _guide()(checks.number_unverified(["28"]), slide)
        assert line.shape == outline_view.MATCH and line.edit is None and not line.cut and line.text == outline_view.not_found(False)


def test_a_sentence_that_only_holds_a_place_is_empty(user_client, db, settings):
    """AI 가 "설치 일정: 미정" 이라고 쓴 장: 비어 있는 것으로 보이고, 지금 적힌 글을 말하고, 뺄 수 있다."""
    p = _answers(db, settings)
    slides = [dict(s) for s in p.outline["slides"]]
    slides[1].update(bullets=["설치 일정: 미정", "낮에도 불을 켜요"], needs_check=["설치 일정"])
    p.outline = {**p.outline, "slides": slides}
    db.commit()
    html = user_client.get(f"/proposals/{p.id}/outline").text
    assert _spots(html, 1) == [("설치 일정이 비어 있어요", ["설치 일정 적기", "이 문장 빼기", "비워 두고 넘어가기"])] and '지금은 "설치 일정: 미정"로 적혀 있고, 비워 두면 그대로 나가요' in unescape(html)
    _press(user_client, p, 1, 0, "add", "설치는 3월 10일에 시작해요")
    db.refresh(p)
    assert p.outline["slides"][1]["bullets"][0] == "설치는 3월 10일에 시작해요"


def test_what_was_left_empty_never_reaches_the_customer_file(db, settings, tmp_path):
    from pptx import Presentation
    from app.deck import build_deck
    p = _answers(db, settings)
    slides = [dict(s) for s in p.outline["slides"]]
    slides[1]["checked"] = list(slides[1]["needs_check"])
    outline = {**p.outline, "slides": slides}
    read = lambda prs: " ".join(sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)  # noqa: E731
    build_deck(outline, tmp_path / "c.pptx", audience="customer")
    customer = Presentation(tmp_path / "c.pptx")
    assert not any(w in read(customer) for w in ("설치 일정", "비워", "비어", "미정")) and not any(s.has_notes_slide and s.notes_slide.notes_text_frame.text for s in customer.slides)
    build_deck(outline, tmp_path / "i.pptx", audience="internal")
    notes = "\n".join(s.notes_slide.notes_text_frame.text for s in Presentation(tmp_path / "i.pptx").slides if s.has_notes_slide)
    assert "[비워 둔 것]\n설치 일정" in notes and f"[확인함]\n{checks.number_unverified(['28'])}" in notes
    slides[1]["bullets"] = ["설치 일정: 미정", "낮에도 불을 켜요"]  # 본문에 그렇게 적혀 있으면 그대로 나간다: 그래서 화면이 말하고 뺄 수 있게 한다
    build_deck({**outline, "slides": slides}, tmp_path / "m.pptx", audience="customer")
    assert "미정" in read(Presentation(tmp_path / "m.pptx"))


def test_the_same_number_written_twice_stays_until_both_are_done(user_client, db, settings):
    p = _answers(db, settings)
    slides = [dict(s) for s in p.outline["slides"]]
    slides[1]["bullets"] = ["전기료가 28% 올랐어요", "가스비도 28% 올랐어요", "그늘이 없어요"]
    p.outline = {**p.outline, "slides": slides}
    db.commit()
    html = _press(user_client, p, 1, 0, "cut").text
    assert _spots(html, 1)[0][0].startswith('"가스비도 28% 올랐어요"')
    _press(user_client, p, 1, 0, "cut")
    db.refresh(p)
    assert p.outline["slides"][1]["bullets"] == ["그늘이 없어요"] and p.outline["slides"][1]["needs_check"] == ["설치 일정"]


def test_words_about_buttons_name_real_ones(user_client, db, settings):
    from app import notices
    from app.routers.proposals import DECK_BUSY
    assert "'PDF로 받기'" in notices.NOTICES["pdf_built"][1] and "'PPT 만들기'" in DECK_BUSY


@pytest.mark.parametrize("sentence, record, what", [("전기료가 3년 사이 28% 올랐어요", "전기료가 28% 늘었다고 함", "숫자가"), ("공사비는 1억 2천만 원이에요", "공사비 1.2억 원", "금액이"), ("3월에 설치를 시작해요", "설치는 3월 10일부터", "날짜가"), ("주차장에 그늘막이 먼저 필요해요", "주차장 그늘막 민원이 많음", "내용이")])
def test_a_record_that_was_found_asks_to_be_opened(sentence, record, what):
    line = _guide([{"label": "첫 방문", "url": "/activities/1"}], {"k0": record})(checks.no_evidence(sentence))
    assert (line.name, line.url, line.how) == ("첫 방문", "/activities/1", f"에 같은 {what} 있어요. 열어서 맞는지 보세요")


@pytest.mark.parametrize("note, label", [(checks.number_unverified(["28"]), "근거 없음"), (checks.no_evidence("전기료가 3년 사이 28% 올랐어요"), "근거 없음"), (f"{checks.UNOPENED}: 전기료가 3년 사이 28% 올랐어요", "본문 미확인")])
def test_finding_the_same_number_does_not_take_the_mark_away(user_client, db, settings, note, label):
    """같은 숫자가 든 자료를 찾아도 사람이 "맞아요" 를 누르기 전까지는 표시도, 남은 곳의 수도 그대로다."""
    p = _answers(db, settings)
    p.outline = {**p.outline, "slides": [{**s, "needs_check": [note] if i == 1 else []} for i, s in enumerate(p.outline["slides"])]}
    act = Activity(title="첫 방문", raw_text="전기료가 28% 늘었다고 함", date=date(2026, 12, 30))
    act.customers = [p.customer]
    db.add(act)
    db.commit()
    url = f"/proposals/{p.id}/outline"
    html = user_client.get(url).text
    card = html.split('id="slide-1"')[1].split('id="slide-2"')[0]
    assert _hows(card) == ["첫 방문에 같은 숫자가 있어요. 열어서 맞는지 보세요"] and f'href="/activities/{act.id}"' in card
    assert _spots(html, 1)[0][0].endswith(f" {label}") and "근거 없음</b>" in card.split('class="slide-text"')[1].split('class="slide-sources"')[0]  # 확인할 곳과 장의 글
    assert "1곳 가운데 0곳을 봤어요" in _strip(html) and "1곳 남음" in card and 'data-remaining="1"' in card
    done = user_client.post(f"{url}/slides/1/check", data={"item": "0", "text": note, "done": "1"}).text
    card = done.split('id="slide-1"')[1].split('id="slide-2"')[0]
    assert "no-src" not in card and "곳 남음" not in card and "1곳을 모두 봤어요" in _strip(done) and _spots(done, 1)[0][0] == "맞다고 확인했어요"


# ---- 이름의 끝 글자와 조사, 같은 문장은 한 번만 (여섯 번째 채점 2027-01-01) ----

NOUNS = ("단가 원가 평가 증가 국가 물가 허가 대가 차이 높이 길이 추이 회의 협의 합의 논의 문의 심의 도로 경로 통로 선로 회로 온도 습도 속도 제도 용도 효과 결과 성과 초과 마을 불만 미만 "
         "전력비단가 제조원가 사업성평가 수요증가 판매가 입찰가 견적가 전문가 인허가 정기회의 사전협의 고객문의 진입도로 대피경로 전기회로 배수로 실내온도 난이도 만족도 완성도 절감효과 분석결과 영업성과 고객불만 설비높이 가격차이").split()


@pytest.mark.parametrize("noun", NOUNS)
def test_a_noun_is_never_cut_as_a_particle(noun):
    for tail in ("", " 확인", " 확인 필요", " 검토 필요", " 필요", " 필요해요", " 미정", " 여부", f"{'이' if (ord(noun[-1]) - 0xAC00) % 28 else '가'} 필요해요", f"{'을' if (ord(noun[-1]) - 0xAC00) % 28 else '를'} 확인"):
        item = f"공장 {noun}{tail}"
        assert slide_text.phrase(item) == f"공장 {noun}", item
    assert slide_text.words(f"{noun} 공장")[0] == noun and slide_text.find({"kind": "bullets", "title": "장", "bullets": [f"{noun} 이야기예요"]}, noun).kind == slide_text.FOUND


@pytest.mark.parametrize("word, bare", [("전력비가", "전력비"), ("설치비를", "설치비"), ("일정이", "일정"), ("보고가", "보고"), ("시청의", "시청"), ("위원회의", "위원회"), ("협회의", "협회"), ("제도로", "제도"), ("담당자와", "담당자"), ("시청과", "시청"), ("사용량이", "사용량"),
                                        ("단가가", "단가"), ("회의에서", "회의"), ("도로는", "도로"), ("온도를", "온도"), ("결과는", "결과")])
def test_particles_are_still_taken_off(word, bare):
    assert slide_text.words(word) == [bare]


def test_the_name_of_an_empty_place_is_whole_in_the_customer_file(user_client, db, settings):
    p = _answers(db, settings)
    slides = [dict(s) for s in p.outline["slides"]]
    slides[1]["needs_check"] = ["전력비 단가 확인 필요"]
    p.outline = {**p.outline, "slides": slides}
    db.commit()
    html = user_client.get(f"/proposals/{p.id}/outline").text
    assert _spots(html, 1) == [("전력비 단가가 비어 있어요", ["전력비 단가 적기", "비워 두고 넘어가기"])] and "원래 글" not in html
    _press(user_client, p, 1, 0, "add", "월 120만 원")
    db.refresh(p)
    assert p.outline["slides"][1]["bullets"][-1] == "전력비 단가: 월 120만 원"


def test_the_first_words_are_shown_when_the_name_is_shorter(user_client, db, settings):
    p = _answers(db, settings)
    slides = [dict(s) for s in p.outline["slides"]]
    slides[1].update(bullets=["전력비가 부담이에요", "낮에도 불을 켜요"], needs_check=[checks.no_evidence("공장 단가가 3년 사이 31% 올랐어요")])
    p.outline = {**p.outline, "slides": slides}
    db.commit()
    html = user_client.get(f"/proposals/{p.id}/outline").text
    assert _spots(html, 1)[0] == ('"공장 단가가 3년 사이 31% 올랐어요" 근거 없음', ["이 문장 채우기", "비워 두고 넘어가기"]) and "이 문장을 채워 주세요" in html


SAME = "전기료가 3년 사이 28% 올랐어요"


def _twice(db, settings):
    p = _answers(db, settings)
    slides = [dict(s) for s in p.outline["slides"]]
    slides[1]["needs_check"] = [checks.number_unverified(["28"]), "설치 일정", checks.no_evidence(SAME), "설치 일정 확인 필요"]
    p.outline = {**p.outline, "slides": slides}
    db.commit()
    return p


def test_the_same_sentence_is_asked_about_once(user_client, db, settings):
    p = _twice(db, settings)
    url = f"/proposals/{p.id}/outline"
    html = user_client.get(url).text
    assert [h for h, _ in _spots(html, 1)] == [f'"{SAME}" 근거 없음', "설치 일정이 비어 있어요"] and "3곳 가운데 0곳을 봤어요" in _strip(html) and "확인할 곳 2곳" in html
    form = re.search(r'<form method="post" action="[^"]+/slides/1/check"[^>]*>(.*?)</form>', html, re.S)[1]
    data = {k: unescape(v) for k, v in re.findall(r'name="([^"]+)" value="([^"]*)"', form)}
    html = user_client.post(f"{url}/slides/1/check", data=data).text
    db.refresh(p)
    assert set(p.outline["slides"][1]["checked"]) == {checks.number_unverified(["28"]), checks.no_evidence(SAME)} and "3곳 가운데 1곳을 봤어요" in _strip(html)
    user_client.post(f"{url}/slides/1/check", data={**data, "done": "0"})
    db.refresh(p)
    assert p.outline["slides"][1]["checked"] == [] and p.outline["slides"][1]["needs_check"][2] == checks.no_evidence(SAME)


def test_cutting_it_settles_every_note_about_it(user_client, db, settings):
    p = _twice(db, settings)
    html = user_client.get(f"/proposals/{p.id}/outline").text
    item = re.search(r'action="[^"]+/slides/1/spot"[^>]*><input type="hidden" name="item" value="(\d)"', html)[1]
    html = _press(user_client, p, 1, int(item), "cut").text
    db.refresh(p)
    s = p.outline["slides"][1]
    assert s["needs_check"] == ["설치 일정", "설치 일정 확인 필요"] and s["handled"] == 1 and "3곳 가운데 1곳을 봤어요" in _strip(html)


@pytest.mark.parametrize("notes", [
    [checks.number_unverified(["28", "31"]), checks.no_evidence(SAME)],  # 다른 문장도 가리키는 항목
    ["공장 단가가 얼마나 올랐는지", "공장 단가가 다른 곳보다 높은지"], ["설치 일정", "설치 금액"], [checks.NO_EVIDENCE_NOTE, checks.WEB_RESEARCH_CHECK]])
def test_different_things_stay_apart(notes):
    slide = {"kind": "bullets", "title": "장", "bullets": [SAME, "수요가 31% 늘었어요"], "needs_check": notes}
    assert slide_text.groups(slide) == [[t] for t in notes]


def test_every_note_of_one_line_is_shown_before_it_is_settled(user_client, db, settings):
    """한 줄로 묶인 항목은 함께 확인되므로, 누르기 전에 그 글이 모두 보인다."""
    p = _answers(db, settings)
    notes = [checks.price_mixed("1억 2천만 원", ["1억 원", "1억 5천만 원"]), checks.no_evidence("공사비는 1억 2천만 원이에요"), "공사비에 철거비가 들어 있는지 확인"]
    slides = [dict(s) for s in p.outline["slides"]]
    slides[1].update(bullets=["공사비는 1억 2천만 원이에요", "낮에도 불을 켜요"], needs_check=notes)
    p.outline = {**p.outline, "slides": slides}
    db.commit()
    grouped = slide_text.groups(p.outline["slides"][1])
    html = unescape(user_client.get(f"/proposals/{p.id}/outline").text)
    assert len(grouped) < len(notes) and len(_spots(html, 1)) == len(grouped)
    rows = re.findall(r'<li class="open">(.*?)</li>', html.split('id="slide-1"')[1].split('<div class="slide-foot">')[0], re.S)
    for texts, row in zip(grouped, rows):
        before = row.split('<div class="spot-acts">')[0]
        assert len(texts) == 1 or all(f'<small class="check-note">{t}</small>' in before for t in texts)


# ---- 되돌리기는 화면이 본 구성안일 때만, 맨 위의 말은 있는 버튼만 ----

def _done_line(html):
    m = re.search(r'<div class="just-done" role="status"><span>(.*?)</span>(.*?)</div>', html, re.S)
    return (m[1], "되돌리기" in m[2]) if m else None


@pytest.mark.parametrize("how", ["cut", "check", "move"])
def test_undo_stops_when_someone_saved_after(user_client, db, settings, how):
    p = _answers(db, settings)
    url = f"/proposals/{p.id}/outline"
    if how == "cut":
        r = _press(user_client, p, 1, 0, "cut")
    elif how == "check":
        r = user_client.post(f"{url}/slides/2/check", data={"item": "0", "text": checks.NO_EVIDENCE_NOTE, "done": "1"})
    else:
        r = user_client.post(f"{url}/slides/3/move", data={"dir": "up"})
    said, can = _done_line(r.text)
    assert can and said in ("뺐어요", "3장을 다 봤어요", "3번째로 옮겼어요")
    user_client.post(f"{url}/slides/5/move", data={"dir": "up"})  # 그사이 동료가 차례를 바꿨다
    if how == "move":
        user_client.post(f"{url}/slides/3/move", data={"dir": "up"})
    db.refresh(p)
    kept = p.outline
    late = _undo(user_client, r.text)
    db.refresh(p)
    assert "그사이 구성안이 바뀌어 되돌릴 수 없어요" in late.text and p.outline == kept
    assert _done_line(user_client.get(str(r.url)).text) == ("그사이 구성안이 바뀌어 되돌릴 수 없어요", False)  # 같은 주소를 다시 열어도 단추 대신 까닭


@pytest.mark.parametrize("at", ["", "2020-01-01T00:00:00", "아무 글"])
@pytest.mark.parametrize("path, data", [("2/check", {"item": "0", "text": checks.NO_EVIDENCE_NOTE, "done": "0"}), ("2/move", {"dir": "down"}), ("1/undo", {})])
def test_undo_needs_the_saved_time(user_client, db, settings, at, path, data):
    p = _answers(db, settings)
    _press(user_client, p, 1, 0, "cut")
    db.refresh(p)
    kept = p.outline
    r = user_client.post(f"/proposals/{p.id}/outline/slides/{path}", data={**data, "undo": "1", "at": at}, follow_redirects=False)
    db.refresh(p)
    assert "notice=slide_undo_late" in r.headers["location"] and p.outline == kept


def test_the_top_line_names_only_the_buttons_that_are_open(user_client, db, settings):
    p = _answers(db, settings)
    url = f"/proposals/{p.id}/outline"
    html = user_client.get(url).text
    assert '맞으면 "맞아요", 다르면 "고치기"나 "이 문장 빼기"를 눌러요.' in unescape(_strip(html)) and html.count("모르면 빼 두세요. 뺀 바로 뒤에는 되돌릴 수 있어요") == 1
    html = _press(user_client, p, 1, 0, "cut").text
    assert '알면 "설치 일정 적기", 모르면 "비워 두고 넘어가기"를 눌러요.' in unescape(_strip(html)) and "모르면 빼 두세요" not in html
    html = user_client.get(f"{url}?open=2").text
    assert '맞으면 "맞아요", 다르면 "고치기"를 눌러요.' in unescape(_strip(html)) and "이 문장 빼기" not in html.split('id="slide-2"')[1].split('id="slide-3"')[0]
    for tail in ("", "/outline?open=5"):  # 펴진 곳이 없으면 버튼 이름을 말하지 않는다
        strip = unescape(_strip(user_client.get(f"/proposals/{p.id}{tail}").text))
        assert "맞는지 보고, 빈 곳은 적거나 비워 둬요." in strip and '"맞아요"' not in strip


# ---- 글이 그대로면 PPT 는 바뀌지 않았다 ----

def _made(client, db, settings):
    p = _answers(db, settings)
    assert client.post(f"/proposals/{p.id}/deck").status_code == 200
    db.refresh(p)
    assert p.status == "deck"
    return p


def test_only_saying_it_is_right_does_not_make_the_file_old(user_client, db, settings):
    p = _made(user_client, db, settings)
    url = f"/proposals/{p.id}/outline"
    assert "확인 전 내용이 고객용에 들어 있을 수 있어요" in user_client.get(url).text
    for i, item, text in ((1, 0, checks.number_unverified(["28"])), (1, 1, "설치 일정"), (2, 0, checks.NO_EVIDENCE_NOTE)):
        html = user_client.post(f"{url}/slides/{i}/check", data={"item": str(item), "text": text, "done": "1"}).text
    db.refresh(p)
    assert p.status == "deck" and "구성안이 바뀌었어요" not in html and "고객용 PPT 내려받기" in _strip(html)
    assert "구성안이 바뀌었어요" not in user_client.get(f"/proposals/{p.id}").text


def test_changed_words_make_the_file_old_and_undo_makes_it_right_again(user_client, db, settings):
    p = _made(user_client, db, settings)
    html = _press(user_client, p, 1, 0, "cut").text
    db.refresh(p)
    assert p.status == "outlined" and "구성안이 바뀌었어요" in user_client.get(f"/proposals/{p.id}").text
    _undo(user_client, html)
    db.refresh(p)
    assert p.status == "deck" and "구성안이 바뀌었어요" not in user_client.get(f"/proposals/{p.id}").text


def test_checking_held_research_still_asks_to_make_it_again(db, settings):
    """확인해야 고객용에 들어가는 장은, 확인하면 PPT 가 달라진다."""
    note = checks.material_unverified("가상 시장 조사", True)
    slide = {"kind": "bullets", "title": "장", "bullets": ["글"], "needs_check": [note, "설치 일정"]}
    rev = lambda **kw: deck_rev({"slides": [{**slide, **kw}]})  # noqa: E731
    assert rev(checked=["설치 일정"], handled=2) == rev() != rev(checked=[note]) and rev(title="다른 장") != rev()


def test_a_file_made_before_the_mark_goes_by_time(db, settings):
    p = _answers(db, settings)
    p.deck_name, p.deck_built_at = "deck-20270101-090000-abc123.pptx", p.outline_updated_at
    assert not deck_is_stale(p)
    p.outline_updated_at = p.deck_built_at + timedelta(seconds=1)
    assert deck_is_stale(p)


# ---- 이름은 확실할 때만, 수는 단위까지 (다시 채점 2027-01-01) ----

AMOUNTS = ("3억 원", "3억원", "3천만 원", "1억 2천만 원", "180만 원", "12억 원", "30%", "12개월", "2년", "24면", "15대", "3월 10일", "4주", "350kW", "1,200명")
LEADS = ("", "금액 ", "투자비 ", "월 이용료 ", "계약 기간 ")
TAILS = ("은 추정입니다", "는 견적 전입니다", "이 맞는지 봐 주세요", "가 바뀔 수 있어요", "을 확인해야 합니다", "를 협의 중입니다", "의 근거가 없어요", "도 추정이에요", "만 적었습니다", "은 확인이 필요합니다", " 확인 필요", " 추정", "")
SENTENCES = [f"{lead}{amount}{tail}" for lead in LEADS for amount in AMOUNTS for tail in TAILS]
PARTICLE = re.compile(r"(?:은|는|이|가|을|를|의|도|만)$")
UNIT_ONLY = re.compile(r"^[\\d,. ]*(?:[십백천만억]+ ?)?(?:원|%|개월|년|면|대|월|일|주|kW|명)")


def test_a_sentence_with_an_amount_is_never_cut_into_a_name():
    """금액·기간·비율·수량·날짜가 든 문장 975개: 이름을 만들지 않고, 낱말에도 단위나 조사만 남은 것이 없다."""
    assert len(SENTENCES) == 975
    bad = []
    for text in SENTENCES:
        spot = slide_text.find({"kind": "bullets", "title": "장", "bullets": ["다른 이야기예요"]}, text)
        left = [w for w in slide_text.words(text) if UNIT_ONLY.match(w) or PARTICLE.search(w) and w != "협의"]
        if spot.kind != slide_text.MISSING or spot.text or slide_text.phrase(text) or left:
            bad.append((text, spot.kind, spot.text, left))
    assert bad == []


@pytest.mark.parametrize("text, name", [
    ("견적 유효기간이 자료에 없어 뺐습니다", ""), ("단가 모름", ""), ("불확실", ""), ("불분명", ""), ("자료 없음", ""), ("수천만 원은 추정", ""), ("투자비 원은", ""), ("원", ""), ("고객의 요구", ""), ("얼마나 올랐는지", ""), ("전력비를 줄인 까닭", ""), ("설치 담당자를 아직 몰라요", ""),
    ("견적 유효기간", "견적 유효기간"), ("투자 금액 확인", "투자 금액"), ("회수 기간 확인 필요", "회수 기간"), ("설치 일정을 확정할 것", "설치 일정"), ("전력비 단가 확인 필요", "전력비 단가"), ("충전 시간", "충전 시간"), ("공장 구조 확인", "공장 구조"), ("CO2 배출량 확인", "CO2 배출량"), ("분전함 위치", "분전함 위치"), ("공사 재료비 확인", "공사 재료비"), ("자재비용 확인 필요", "자재비용")])
def test_a_name_is_used_only_when_it_is_sure(text, name):
    assert slide_text.phrase(text) == name


@pytest.mark.parametrize("item, line, found", [
    ("3억 원은 추정입니다", "전력비 3억 원 절감", True), ("금액 3억원은 견적 전입니다", "전력비 3억 원 절감", True), ("절감률 30%는 추정입니다", "절감률 30% 예상", True), ("계약 12개월은 협의 전입니다", "계약은 1년이에요", True), ("공사비 1억 2천만 원은 추정", "공사비 1.2억원", True), ("3월 10일은 예정이에요", "설치는 3월 10일", True),
    ("3억 원은 추정입니다", "전력비 2억 원 절감", False), ("3억 원은 추정입니다", "계약은 3개월", False), ("투자비 12억 원은 추정", "계약은 12개월", False), ("3천만 원은 추정입니다", "공사비 1억 3천만 원", False), ("3월 10일은 예정이에요", "설치는 3월 15일", False), ("절감률 30%는 추정입니다", "절감률 3% 예상", False), ("담당자 1명 확인", "버스 1명", False)])
def test_numbers_are_matched_with_their_units(item, line, found):
    spot = slide_text.find({"kind": "bullets", "title": "장", "bullets": ["첫 줄이에요", line]}, item)
    assert (spot.kind, spot.piece) == ((slide_text.FOUND, line) if found else (slide_text.MISSING, ""))


def _customer_words(app, p):
    from pptx import Presentation

    deck = Presentation(str(app.state.settings.decks_dir / str(p.id) / p.deck_name))
    return "\n".join(shape.text_frame.text for slide in deck.slides for shape in slide.shapes if shape.has_text_frame)


@pytest.mark.parametrize("item, value, want", [("금액 7억 원은 견적 전입니다", "공사비는 견적 뒤에 정해요", "공사비는 견적 뒤에 정해요"), ("견적 유효기간이 자료에 없어 뺐습니다", "30일", "30일"), ("월 이용료 180만 원은 협의 전입니다", "월 190만 원", "월 190만 원"), ("보증 기간 확인 필요", "2년", "보증 기간: 2년")])
def test_what_is_written_is_what_the_customer_reads(app, user_client, db, settings, item, value, want):
    p = _answers(db, settings)
    slides = [dict(s) for s in p.outline["slides"]]
    slides[1].update(bullets=["낮에도 불을 켜요", "그늘이 없어요"], icons=[], needs_check=[item])
    p.outline = {**p.outline, "slides": slides}
    db.commit()
    html = user_client.get(f"/proposals/{p.id}/outline").text
    (head, buttons), = _spots(html, 1)
    if want == value:
        assert head == f'"{item}"' and buttons == ["이 문장 채우기", "비워 두고 넘어가기"] and "이 문장을 채워 주세요" in html and '알면 "이 문장 채우기"' in unescape(_strip(html))
    _press(user_client, p, 1, 0, "add", value)
    db.refresh(p)
    assert p.outline["slides"][1]["bullets"][-1] == want
    assert user_client.post(f"/proposals/{p.id}/deck").status_code == 200
    db.refresh(p)
    said = _customer_words(app, p)
    assert all(x in said for x in want.split(": ")) and item not in said and not re.search(r"(?:원은|유효기간이|이용료 원)", said) and (want != value or f": {value}" not in said)


@pytest.mark.parametrize("item, lines, found", [
    # 수가 단위까지 적힌 항목: 같은 수가 없으면 그 낱말이 문장에 있어야 한다. 값의 꼴만 닮은 문장은 아니다
    ("면적 1,200㎡는 확인 필요", ["전력비 3억 원 절감", "공사는 6개월"], ""), ("이용 요금 180만 원은 추정", ["전력비 3억 원 절감", "공사는 6개월"], ""), ("설치 기간 90일은 협의 전", ["전력비 3억 원 절감", "공사는 6개월"], ""), ("수량 24대는 확인 필요", ["공사는 6개월"], ""),
    ("면적 1,200㎡는 확인 필요", ["전력비 3억 원 절감", "대상 면적이 넓어요"], "대상 면적이 넓어요"), ("면적 1,200㎡는 확인 필요", ["대상은 1,200㎡예요"], "대상은 1,200㎡예요"),
    # 값이 없다거나 뺐다고 말하는 항목: 그 값의 낱말이 문장에 있어야 한다
    ("전력비 단가가 자료에 없습니다", ["전력비 3억 원 절감", "공사는 6개월"], ""), ("전력비 단가를 뺐습니다", ["전력비 3억 원 절감"], ""), ("전력비 상승률은 자료에 없어 넣지 않았습니다", ["전력비 3억 원 절감"], ""), ("공사 일정을 찾지 못했어요", ["공사는 6개월"], ""), ("공사 기간 없음", ["공사는 6개월"], ""),
    ("전력비 단가가 자료에 없습니다", ["전력비 3억 원 절감", "전력비 단가가 올랐어요"], "전력비 단가가 올랐어요"),
    ("전력비 절감의 근거가 없어요", ["전력비 3억 원 절감"], "전력비 3억 원 절감"),  # 근거가 없다는 말은 값이 없다는 말이 아니다
    ("설치 일정", ["설치는 3월이에요"], "설치는 3월이에요")])
def test_a_line_that_only_looks_alike_is_not_pointed_at(item, lines, found):
    spot = slide_text.find({"kind": "bullets", "title": "장", "bullets": lines}, item)
    assert (spot.kind, spot.piece) == ((slide_text.FOUND, found) if found else (slide_text.MISSING, "")) and (found or not spot.text or spot.text == slide_text.phrase(item))


STATES = ("불분명", "미확인", "재확인", "재확인 필요", "미확정", "미정", "재검토", "재검토 필요", "추가 확인", "추가 확인 필요", "재산정", "재산정 필요", "확인 요망", "확인 불가", "확인 중", "검토 중", "협의 필요", "협의 중", "미제출", "불확실", "비공개", "무관", "추정", "가정", "예정", "예상",
          "최종 확인 필요", "별도 확인", "확인", "확인 필요", "검토 필요", "필요", "여부", "확인해 주세요", "확인할 것", "확인이 필요해요", "재확인이 필요합니다", "미확인.", "재확인 여부")
THINGS = ("단가", "견적", "일정", "면적", "담당자", "전력비 단가", "설치 일정", "투자 금액", "보증 기간", "공사 원가", "주민 협의", "진입 도로", "회의 장소", "CO2 배출량", "추가 설비", "미세먼지 농도", "재고 수량", "예산", "가격")


def test_a_name_is_made_only_of_whole_words_of_the_note():
    """끝말과 이름을 모두 엮는다: 나온 이름은 원래 글에 있는 온전한 낱말뿐이고, 한 글자 꼬리가 남지 않는다."""
    bad = []
    for thing in THINGS:
        for state in STATES:
            for text in (f"{thing} {state}", f"{thing}{'이' if slide_text.final_consonant(thing) else '가'} {state}", f"{thing}: {state}"):
                name = slide_text.phrase(text)
                if name and (not set(name.split()) <= set(re.split(r"[ :]+", text.replace(f"{thing}이 ", f"{thing} ").replace(f"{thing}가 ", f"{thing} "))) or any(len(w) < 2 for w in name.split()) or not name.startswith(thing)):
                    bad.append((text, name))
    assert bad == []
    for thing in THINGS:  # 온전히 뗄 수 있는 끝말이면 이름을 쓴다
        assert {slide_text.phrase(f"{thing} {s}") for s in ("확인", "확인 필요", "검토 필요", "미정", "확인해 주세요")} == {thing}
        assert {slide_text.phrase(f"{thing} {s}") for s in ("미확인", "불확실", "불분명", "재확인 필요", "미확정", "재검토", "추가 확인", "재산정", "확인 요망", "확인 불가", "검토 중")} == {""}


def test_a_note_that_says_it_is_not_confirmed_is_shown_as_it_is(user_client, db, settings):
    p = _answers(db, settings)
    slides = [dict(s) for s in p.outline["slides"]]
    slides[1].update(bullets=["낮에도 불을 켜요", "그늘이 없어요"], icons=[], needs_check=["단가 미확인", "견적 재확인 필요"])
    p.outline = {**p.outline, "slides": slides}
    db.commit()
    html = user_client.get(f"/proposals/{p.id}/outline").text
    assert [h for h, _ in _spots(html, 1)] == ['"단가 미확인"', '"견적 재확인 필요"']
    _press(user_client, p, 1, 0, "add", "월 120만 원")
    db.refresh(p)
    assert p.outline["slides"][1]["bullets"][-1] == "월 120만 원"

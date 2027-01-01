"""AI 대화 넓히기 Task 3: 전용 대화 화면 `/ai/{code}/{id}` 과 상세 화면의 입구 카드."""
import re

import pytest
from sqlalchemy import select

from app import cowork
from app.models import AIMessage, AIThread, Customer, Initiative, Opportunity, Partner, Solution, Strategy, User
from tests.conftest import nloc


def _tok(client, url):
    m = re.search(r'name="_tok" value="([^"]+)"', client.get(url).text)
    return m.group(1) if m else ""


def _solution_with_thread(db, title="빈 칸 채우기"):
    s = Solution(name="스마트 배전반", stage="tapping")
    db.add(s)
    db.commit()
    t = AIThread(target_type="solution", target_id=s.id, title=title)
    db.add(t)
    db.flush()
    db.add(AIMessage(thread_id=t.id, role="user", content="지난 질문"))
    db.add(AIMessage(thread_id=t.id, role="assistant", content="지난 답"))
    db.commit()
    return s, t


def test_chat_page_shows_threads_and_context(user_client, db):
    s, t = _solution_with_thread(db)
    r = user_client.get(f"/ai/solution/{s.id}")
    assert r.status_code == 200 and "AI 대화" in r.text and "기록으로 돌아가기" in r.text
    assert 'id="cowork-thread"' in r.text and "비어 있음" in r.text  # 빈 칸 표시 (요약이 비었다)
    assert f'href="/solutions/{s.id}"' in r.text  # 기록으로 돌아가기·경로
    assert "고객 반응 확인" in r.text and "지난 질문" in r.text and "빈 칸 채우기" in r.text
    assert f'href="/ai/solution/{s.id}?thread={t.id}"' in r.text and f'href="/ai/solution/{s.id}?thread=new"' in r.text
    crumbs = r.text.split('class="breadcrumb')[1].split("</nav>")[0]
    assert "솔루션" in crumbs and "스마트 배전반" in crumbs and "AI 대화" in crumbs
    assert 'id="alignment"' in r.text  # 정렬 판단이 있는 대상
    new = user_client.get(f"/ai/solution/{s.id}?thread=new").text
    assert "지난 질문" not in new and 'action="/cowork/solution/' in new


def test_chat_page_pending_count(user_client, db):
    p = Partner(name="그린에너지")
    db.add(p)
    db.commit()
    t = AIThread(target_type="partner", target_id=p.id, title="t")
    db.add(t)
    db.flush()
    db.add(AIMessage(thread_id=t.id, role="assistant", content="a",
                     suggestions=cowork.clean_suggestions([{"kind": "memo", "value": "연락 자주", "evidence": ""}], "partner", "")))
    db.add(AIMessage(thread_id=t.id, role="assistant", content="b",
                     suggestions=[{**s, "state": "ignored"} for s in cowork.clean_suggestions([{"kind": "memo", "value": "무시한 것", "evidence": ""}], "partner", "")]))
    db.commit()
    page = user_client.get(f"/ai/partner/{p.id}").text
    ctx = page.split('class="card stack cowork-context"')[1].split("</section>")[0]
    assert '<dt>반영 대기</dt><dd><span class="badge tone-brand">1</span></dd>' in ctx  # 무시한 제안은 세지 않는다
    assert 'id="alignment"' not in page  # 파트너는 정렬 판단이 없다
    detail = user_client.get(f"/partners/{p.id}").text
    entry = detail.split('id="cowork"')[1].split("</section>")[0]
    assert "반영 대기 1" in entry


def test_solution_detail_has_entry_card_not_inline_chat(user_client, db):
    s, t = _solution_with_thread(db)
    page = user_client.get(f"/solutions/{s.id}").text
    assert f'href="/ai/solution/{s.id}?thread=new"' in page and 'id="cowork-thread"' not in page
    assert f'href="/ai/solution/{s.id}?thread={t.id}"' in page and f'href="/ai/solution/{s.id}"' in page
    for code, obj in (("partner", Partner(name="p")), ("opportunity", Opportunity(name="o", customer=Customer(name="c")))):
        db.add(obj)
        db.commit()
        page = user_client.get(f"{ {'partner': '/partners', 'opportunity': '/opportunities'}[code] }/{obj.id}").text
        assert f'href="/ai/{code}/{obj.id}"' in page and f"/ai/{code}/{obj.id}?thread=new" not in page and 'id="cowork-thread"' not in page  # 대화가 없으면 여는 버튼 하나만


def test_entry_card_lists_recent_five(user_client, db):
    s = Solution(name="x")
    db.add(s)
    db.commit()
    for n in range(7):
        db.add(AIThread(target_type="solution", target_id=s.id, title=f"대화{n}"))
    db.commit()
    entry = user_client.get(f"/solutions/{s.id}").text.split('id="cowork"')[1].split("</section>")[0]
    assert entry.count("?thread=") - entry.count("?thread=new") == 5 and "대화 7" in entry


def test_space_detail_keeps_panel_and_links_chat_page(user_client, db):
    st = Strategy(title="공공 에너지")
    item = Initiative(title="실증 추진", strategy=st)
    db.add_all([st, item])
    db.commit()
    for url, code, oid in ((f"/initiatives/{item.id}", "initiative", item.id), (f"/strategies/{st.id}", "strategy", st.id)):
        page = user_client.get(url).text
        assert 'id="cowork-thread"' in page and f'href="/ai/{code}/{oid}"' in page and "넓게 보기" in page
    r = user_client.get(f"/ai/initiative/{item.id}")
    assert r.status_code == 200 and f'href="/initiatives/{item.id}"' in r.text


def test_new_thread_from_chat_page_redirects_back_to_chat_page(user_client, db, fake_claude):
    s = Solution(name="스마트 배전반")
    db.add(s)
    db.commit()
    r = user_client.post(f"/cowork/solution/{s.id}/threads", data={"message": "빈 칸을 채워 줘", "_tok": _tok(user_client, f"/ai/solution/{s.id}?thread=new")},
                         follow_redirects=False)
    t = db.scalars(select(AIThread)).one()
    assert nloc(r) == f"/ai/solution/{s.id}?thread={t.id}"
    page = user_client.get(nloc(r)).text
    assert "빈 칸을 채워 줘" in page and "대기 중" in page


def test_validation_error_rerenders_chat_page_with_text(user_client, db):
    s, t = _solution_with_thread(db)
    long = "가" * (cowork.MAX_MESSAGE + 1)
    r = user_client.post(f"/cowork/threads/{t.id}/messages", data={"message": long})
    assert r.status_code == 400 and long in r.text and "기록으로 돌아가기" in r.text and 'id="cowork-thread"' in r.text
    r = user_client.post(f"/cowork/solution/{s.id}/threads", data={"message": "  ", "_tok": _tok(user_client, f"/ai/solution/{s.id}?thread=new")})
    assert r.status_code == 400 and "메시지를 입력해 주세요" in r.text and "기록으로 돌아가기" in r.text


@pytest.mark.ai_gate
def test_chat_page_readable_when_ai_off(user_client, db):
    s, t = _solution_with_thread(db)
    r = user_client.get(f"/ai/solution/{s.id}?thread={t.id}")
    assert r.status_code == 200 and "지난 질문" in r.text and "지난 답" in r.text
    send = re.search(r"<button[^>]*>보내기</button>", r.text).group(0)
    assert "disabled" in send


def test_chat_page_404_for_unknown_target(user_client, db):
    assert user_client.get("/ai/solution/999").status_code == 404
    assert user_client.get("/ai/nothing/1").status_code == 404
    assert user_client.get("/ai/research_report/1/suggestion:1").status_code == 404  # 리서치 항목은 대상이 더해질 때 (Task 8)
    assert user_client.get("/ai/inbox").status_code == 200  # 제안함 주소는 그대로


def test_entry_card_forwards_old_thread_link(user_client, db):
    """옛 주소 `상세?thread=<번호>` 로 오면 입구 카드의 "AI와 대화"가 그 대화를 연다 (이 기록의 대화만)."""
    s, t = _solution_with_thread(db)
    newer = AIThread(target_type="solution", target_id=s.id, title="더 최근 대화")
    other = Solution(name="다른 것")
    db.add_all([newer, other])
    db.commit()
    stranger = AIThread(target_type="solution", target_id=other.id, title="남의 대화")
    db.add(stranger)
    db.commit()

    def primary(url):
        entry = user_client.get(url).text.split('id="cowork"')[1].split("</section>")[0]
        return re.search(r'class="button small" href="([^"]+)">AI와 대화<', entry).group(1)  # 파란 버튼은 띠에 하나뿐이라 회색이다

    assert primary(f"/solutions/{s.id}?thread={t.id}") == f"/ai/solution/{s.id}?thread={t.id}"
    assert primary(f"/solutions/{s.id}") == f"/ai/solution/{s.id}"
    assert primary(f"/solutions/{s.id}?thread={stranger.id}") == f"/ai/solution/{s.id}"
    assert primary(f"/solutions/{s.id}?thread=abc") == f"/ai/solution/{s.id}"


def test_thread_delete_confirm_returns_to_thread(user_client, db):
    """대화 지우기 확인 화면: 취소는 그 대화로, 경로는 "AI 대화" 목록에서 시작한다."""
    kim = db.scalars(select(User).where(User.username == "kim")).one()
    s, t = _solution_with_thread(db)
    t.created_by_id = kim.id
    db.commit()
    page = user_client.get(f"/cowork/threads/{t.id}/delete").text
    crumbs = page.split('class="breadcrumb')[1].split("</nav>")[0]
    assert 'href="/ai/threads"' in crumbs and "AI 대화" in crumbs
    assert f'href="/ai/solution/{s.id}?thread={t.id}"' in page
    st = Strategy(title="공공 에너지")
    db.add(st)
    db.commit()
    ts = AIThread(target_type="strategy", target_id=st.id, title="방향 대화", created_by_id=kim.id)
    db.add(ts)
    db.commit()
    assert f'href="/strategies/{st.id}?thread={ts.id}#cowork"' in user_client.get(f"/cowork/threads/{ts.id}/delete").text

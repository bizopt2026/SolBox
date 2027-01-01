"""폼 표시 값 정리 (2027-01-01): 폼에 싣는 고침 표시는 설정의 값을 섞어 만들고, 견주는 법과 저장해 둔 표시는 그대로다."""
import re

from app import cowork, guards
from app.models import Customer, User


def _mark(html: str) -> str:
    return re.search(r'name="_rev" value="([^"]+)"', html).group(1)


def test_form_marks_depend_on_the_server_key(user_client, db, settings):
    c = Customer(name="가나시")
    db.add(c)
    db.commit()
    url = f"/customers/{c.id}"
    mark = _mark(user_client.get(f"{url}/edit").text)
    assert mark == guards.rev_of(c) and re.fullmatch(r"[0-9a-f]{10}\.[0-9a-f]{10}", mark) and mark != guards.kept_rev(c)
    try:
        guards.use_key("다른 서버의 값")
        assert guards.rev_of(c) != mark
    finally:
        guards.use_key(settings.secret_key)
    assert guards.rev_of(c) == mark  # 다시 떠도 같은 값이라 열어 둔 폼을 그대로 저장할 수 있다
    assert user_client.post(url, data={"name": "가나시청", "_rev": mark}, follow_redirects=False).status_code == 303
    r = user_client.post(url, data={"name": "다라시", "_rev": mark})
    assert r.status_code == 409 and guards.CHANGED_ELSEWHERE in r.text
    db.expire_all()
    assert db.get(Customer, c.id).name == "가나시청"


def test_account_forms_use_the_same_mark(admin_client, db):
    page = admin_client.get("/admin/users").text
    marks = set(re.findall(r'name="_rev" value="([^"]+)"', page))
    users = db.query(User).all()
    assert users and all(guards.rev_of(u) in marks and guards.kept_rev(u) not in marks for u in users)


def test_marks_kept_with_ai_suggestions_do_not_change(db):
    """이미 저장된 AI 제안의 표시는 전과 같은 값으로 견준다: 값을 바꾸면 기다리던 제안을 반영하지 못한다."""
    import hashlib

    c = Customer(name="가나시")
    db.add(c)
    db.commit()
    plain = lambda t: hashlib.sha1(t.encode("utf-8")).hexdigest()[:10]
    assert cowork.basis_rev(c) == guards.kept_rev(c) == f"{plain(f'customers:{c.id}:{c.created_at.isoformat()}')}.{plain(c.updated_at.isoformat())}"

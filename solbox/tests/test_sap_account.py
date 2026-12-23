"""SAP 계정 저장 (2026-12-23). 값은 모두 가짜다. Windows 자격 증명 관리자는 Windows CI(cli-windows)에서만 진짜로 쓴다."""
import logging
import re
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path

import pytest

from app import sap_account, wincred

ROOT = Path(__file__).parent.parent
FAKE_USER, FAKE_PW = "TESTUSER01", "Fake-Pw|한글#9 "
INI = "# 설명 PASSWD 줄\r\nCONN=시험 연결\r\nUSERID=FILEUSER\r\nPASSWD=" + "old-fake-1" + "\r\nLANGU=KO\r\n"


@pytest.fixture
def vault(monkeypatch, tmp_path):
    """가짜 보관함 + 임시 설정 파일."""
    box = {}

    def write(target, user, secret):
        box[target] = wincred.Credential(user, secret.encode("utf-16-le"), datetime(2026, 12, 23, 16, 40))

    monkeypatch.setattr(wincred, "available", lambda: True)
    monkeypatch.setattr(wincred, "read", box.get)
    monkeypatch.setattr(wincred, "write", write)
    monkeypatch.setattr(wincred, "delete", lambda t: box.pop(t, None) is not None)
    monkeypatch.setattr(sap_account, "INI_PATH", tmp_path / "sap-config.ini")
    return box


@pytest.fixture
def here(monkeypatch):
    monkeypatch.setattr(sap_account, "on_this_pc", lambda scope: True)


def _ini(text=INI, enc="utf-16-le", bom=b"\xff\xfe"):
    sap_account.INI_PATH.write_bytes(bom + text.encode(enc))


def _csrf(client):
    return re.search(r'name="csrf" value="([^"]+)"', client.get("/admin/system").text).group(1)


def _post(client, path="", **data):
    return client.post(f"/admin/system/sap{path}", data={"csrf": _csrf(client), **data}, follow_redirects=False)


# ---- 저장·바꾸기·지우기 ----


def test_save_shows_only_that_it_is_saved(admin_client, vault, here, caplog, settings):
    caplog.set_level(logging.DEBUG)
    r = _post(admin_client, sap_user=FAKE_USER, sap_password=FAKE_PW)
    assert r.status_code == 303 and "notice=sap_saved&" in r.headers["location"] and r.headers["location"].endswith("#sap-account")
    assert vault["SolBox/sap"].user == FAKE_USER and vault["SolBox/sap"].blob.decode("utf-16-le") == FAKE_PW  # 앞뒤 빈칸도 그대로
    page = admin_client.get("/admin/system").text
    card = page.split('id="sap-account"')[1].split("</section>")[0]
    assert "저장됨" in card and "12월 23일" in card and "바꾸기" in card
    assert FAKE_PW not in page and FAKE_USER not in page, "아이디·비밀번호는 다시 그리지 않는다"
    assert FAKE_PW not in caplog.text and FAKE_USER not in caplog.text and FAKE_PW not in r.headers["location"]
    for f in settings.data_dir.rglob("*"):  # DB·로그·백업 재료에 없다
        if f.is_file():
            raw = f.read_bytes()
            assert FAKE_PW.encode() not in raw and FAKE_PW.encode("utf-16-le") not in raw and FAKE_USER.encode() not in raw, f


def test_change_keeps_the_id_when_left_blank_and_clear_removes(admin_client, vault, here):
    _post(admin_client, sap_user=FAKE_USER, sap_password="fake-one")
    _post(admin_client, sap_user="", sap_password="fake-two")
    assert (vault["SolBox/sap"].user, vault["SolBox/sap"].blob.decode("utf-16-le")) == (FAKE_USER, "fake-two")
    assert "notice=sap_cleared" in _post(admin_client, "/clear").headers["location"] and not vault
    assert "notice=sap_nothing_saved" in _post(admin_client, "/clear").headers["location"]


@pytest.mark.parametrize("user,pw", [("", "fake"), (FAKE_USER, ""), (FAKE_USER, "x" * 41), ("u" * 41, "fake"), (FAKE_USER, "a\nb"), ("a\x00b", "fake")])
def test_bad_input_is_not_saved_nor_echoed(admin_client, vault, here, user, pw):
    r = _post(admin_client, sap_user=user, sap_password=pw)
    assert "notice=sap_bad_input" in r.headers["location"] and not vault


# ---- 누가, 어디서 ----


def test_only_admins(user_client, vault, here):
    assert user_client.get("/admin/system").status_code == 403
    for path in ("", "/move", "/clear"):
        assert user_client.post(f"/admin/system/sap{path}", data={"sap_user": FAKE_USER, "sap_password": FAKE_PW}).status_code == 403
    assert not vault


def test_form_token_is_required(admin_client, vault, here):
    token = _csrf(admin_client)
    for bad in ("", token + "x", "한글"):
        assert admin_client.post("/admin/system/sap", data={"csrf": bad, "sap_user": FAKE_USER, "sap_password": FAKE_PW}).status_code == 403
    assert not vault


def test_other_pc_cannot_save_and_sees_no_form(admin_client, vault, monkeypatch):
    monkeypatch.setattr(sap_account, "on_this_pc", lambda scope: True)
    token = _csrf(admin_client)
    monkeypatch.undo()  # 진짜 판정: TestClient 는 이 PC 가 아니다
    monkeypatch.setattr(wincred, "available", lambda: True)
    monkeypatch.setattr(wincred, "read", lambda t: None)
    monkeypatch.setattr(wincred, "write", lambda *a: pytest.fail("저장하면 안 된다"))
    page = admin_client.get("/admin/system").text
    assert 'name="sap_password"' not in page and "sap_account.ps1 -Save" in page
    r = admin_client.post("/admin/system/sap", data={"csrf": token, "sap_user": FAKE_USER, "sap_password": FAKE_PW}, follow_redirects=False)
    assert "notice=sap_not_here" in r.headers["location"]


@pytest.mark.parametrize("client,server,ok", [
    ("127.0.0.1", "127.0.0.1", True), ("::1", "::1", True), ("192.0.2.10", "192.0.2.10", True), ("::ffff:192.0.2.10", "192.0.2.10", True),
    ("192.0.2.11", "192.0.2.10", False), ("testclient", "testserver", False), ("192.0.2.11", "testserver", False), ("", "", False),
])
def test_on_this_pc(client, server, ok):
    assert sap_account.on_this_pc({"client": (client, 5), "server": (server, 80)}) is ok


def test_on_this_pc_without_addresses():
    assert sap_account.on_this_pc({"client": None, "server": None}) is False


# ---- 옛 설정 파일 ----


@pytest.mark.parametrize("enc,bom", [("utf-16-le", b"\xff\xfe"), ("utf-16-le", b""), ("utf-8", b"\xef\xbb\xbf"), ("cp949", b"")])
def test_move_from_the_config_file_blanks_only_the_password(admin_client, vault, here, enc, bom):
    _ini(enc=enc, bom=bom)
    page = admin_client.get("/admin/system").text
    assert "글자 그대로 남아 있어요" in page and "old-fake-1" not in page and "FILEUSER" not in page
    assert "notice=sap_saved_cleared" in _post(admin_client, "/move").headers["location"]
    assert (vault["SolBox/sap"].user, vault["SolBox/sap"].blob.decode("utf-16-le")) == ("FILEUSER", "old-fake-1")
    assert sap_account.INI_PATH.read_bytes() == bom + INI.replace("old-fake-1", "").encode(enc)
    assert "글자 그대로 남아 있어요" not in admin_client.get("/admin/system").text
    assert "notice=sap_nothing_to_move" in _post(admin_client, "/move").headers["location"]


def test_saving_a_new_password_also_blanks_the_file(admin_client, vault, here):
    _ini()
    assert "notice=sap_saved_cleared" in _post(admin_client, sap_user="", sap_password="fake-new").headers["location"]
    assert vault["SolBox/sap"].user == "FILEUSER" and b"o\x00l\x00d" not in sap_account.INI_PATH.read_bytes()


def test_move_does_not_overwrite_a_saved_account(admin_client, vault, here):
    _post(admin_client, sap_user=FAKE_USER, sap_password="fake-newer")
    _ini()
    assert "notice=sap_file_cleared" in _post(admin_client, "/move").headers["location"]
    assert vault["SolBox/sap"].blob.decode("utf-16-le") == "fake-newer" and "PASSWD" not in sap_account._file_values(sap_account.INI_PATH)


def test_file_keeps_the_password_when_storing_fails(admin_client, vault, here, monkeypatch):
    _ini()
    before = sap_account.INI_PATH.read_bytes()
    for broken in (lambda *a: None, lambda *a: (_ for _ in ()).throw(wincred.CredError(1312))):  # 저장이 안 남음 / Windows 오류
        monkeypatch.setattr(wincred, "write", broken)
        assert "notice=sap_store_failed" in _post(admin_client, "/move").headers["location"]
    assert sap_account.INI_PATH.read_bytes() == before


def test_page_opens_when_the_vault_cannot_be_read(admin_client, vault, monkeypatch):
    def boom(t):
        raise wincred.CredError(5)

    monkeypatch.setattr(wincred, "read", boom)
    assert "확인 못 함" in admin_client.get("/admin/system").text


# ---- 보관함·스크립트 ----


def test_credential_repr_hides_values():
    text = repr(wincred.Credential(FAKE_USER, FAKE_PW.encode()))
    assert FAKE_USER not in text and "Fake" not in text


@pytest.mark.skipif(sys.platform == "win32", reason="Windows 가 아닌 곳")
def test_not_available_off_windows():
    assert wincred.available() is False and wincred.read("SolBox/x") is None
    with pytest.raises(wincred.CredError):
        wincred.write("SolBox/x", "u", "p")
    with pytest.raises(wincred.CredError):
        wincred.delete("SolBox/x")


def test_scripts_use_the_same_place_and_never_the_command_line():
    lib = (ROOT / "scripts" / "sap_credential.ps1").read_text(encoding="utf-8-sig")
    sync = (ROOT / "scripts" / "sap_sync.ps1").read_text(encoding="utf-8-sig")
    vbs = (ROOT / "scripts" / "sap_download.vbs").read_text(encoding="ascii")
    assert f'$SapCredTarget = "{sap_account.TARGET}"' in lib and "LOCAL_MACHINE = 2" in lib
    assert "[SolBox.SapCred]::Run(" in sync and "stdin 2>&1" in sync and "GetNetworkCredential" not in lib + sync
    assert sap_account.INI_PATH.name == "sap-config.ini" and sap_account.INI_PATH.parent == ROOT  # sap_sync.ps1 의 기본 자리
    logged = re.findall(r"(?im)^\s*(?:Log|WScript\.Echo|Fail)\b.*$", vbs)
    assert logged and not [x for x in logged if re.search(r"&\s*(PASSWD|USERID)\b", x)]


@pytest.mark.skipif(sys.platform != "win32", reason="진짜 Windows 자격 증명 관리자")
def test_real_vault_round_trip_and_powershell_reads_the_same():
    target = f"SolBox/test-{uuid.uuid4().hex}"
    try:
        assert wincred.read(target) is None and wincred.delete(target) is False
        wincred.write(target, FAKE_USER, "first-fake")
        wincred.write(target, FAKE_USER, FAKE_PW)
        got = wincred.read(target)
        assert (got.user, got.blob.decode("utf-16-le")) == (FAKE_USER, FAKE_PW)
        assert abs((datetime.now() - got.written_at).total_seconds()) < 120
        lib = ROOT / "scripts" / "sap_credential.ps1"
        script = f". '{lib}'; $c = 0; [SolBox.SapCred]::WrittenAt('{target}') -ne $null; [SolBox.SapCred]::Run('{target}', 'cmd.exe', '/d /c more', [ref]$c)"
        out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script], capture_output=True, text=True, timeout=120)
        want = "|".join("".join(f"{ord(c):04X}" for c in v) for v in (FAKE_USER, FAKE_PW))
        assert "True" in out.stdout and want in out.stdout, (out.stdout, out.stderr)
    finally:
        wincred.delete(target)
    assert wincred.read(target) is None

"""SAP 계정 저장 (2026-12-23). 값은 모두 가짜다. Windows 자격 증명 관리자는 Windows CI(cli-windows)에서만 진짜로 쓴다."""
import logging
import os
import re
import shutil
import subprocess
import sys
import uuid
from datetime import date, datetime
from pathlib import Path

import pytest

from app import dept_inbox, sap_account, ui, wincred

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
    assert "저장됨" in card and ui.short_date(date(2026, 12, 23), date.today()) in card and "바꾸기" in card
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
    assert "[SolBox.SapCred]::RunSapDownload(" in sync and "GetNetworkCredential" not in lib + sync
    assert sap_account.INI_PATH.name == "sap-config.ini" and sap_account.INI_PATH.parent == ROOT  # sap_sync.ps1 의 기본 자리
    logged = re.findall(r"(?im)^\s*(?:Log|WScript\.Echo|Fail)\b.*$", vbs)
    assert logged and not [x for x in logged if re.search(r"&\s*(PASSWD|USERID)\b", x)]


# ---- 비밀번호를 받는 프로그램 고정 (보안 검토 2026-12-23) ----


def test_receiver_is_fixed_in_the_source():
    """프로그램·스크립트·저장 이름을 부르는 쪽이 고를 수 없다: 여는 곳은 하나, 대상은 상수뿐."""
    lib = (ROOT / "scripts" / "sap_credential.ps1").read_text(encoding="utf-8-sig")
    assert lib.count("new ProcessStartInfo(") == 1 and "new ProcessStartInfo(host, arguments)" in lib and "Process.Start(" not in lib
    assert 'string host = Path.Combine(Environment.SystemDirectory, "cscript.exe");' in lib
    assert 'const string SCRIPT = @"__SAP_DOWNLOAD_VBS__";' in lib
    assert '.Replace("__SAP_DOWNLOAD_VBS__", (Join-Path $PSScriptRoot "sap_download.vbs"))' in lib
    assert f'const string SAP_TARGET = "{sap_account.TARGET}";' in lib and lib.count("PtrToStringUni(") == 1
    public = re.findall(r"public static \S+ (\w+)\(([^)]*)\)", lib)
    assert dict(public) == {
        "WrittenAt": "string target", "Save": "string target, string user, SecureString password", "Remove": "string target",
        "RunSapDownload": "bool useSaved, string configPath, string inboxDir, out int exitCode",
    }
    sync = (ROOT / "scripts" / "sap_sync.ps1").read_text(encoding="utf-8-sig")
    assert not re.search(r"cmd\.exe|cscript|Start-Process|Invoke-Expression", sync)


def _powershell(script, **kw):
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script], capture_output=True, text=True, timeout=120, **kw)


@pytest.fixture
def lab(tmp_path):
    """스크립트 사본 + 받은 한 줄을 그대로 되돌리는 가짜 sap_download.vbs. 진짜 SAP 는 부르지 않는다."""
    folder = tmp_path / "scripts"
    folder.mkdir()
    shutil.copy(ROOT / "scripts" / "sap_credential.ps1", folder)
    (folder / "sap_download.vbs").write_text(
        'WScript.Echo "HOST|" & WScript.FullName\r\nWScript.Echo "ARGS|" & WScript.Arguments.Count & "|" & WScript.Arguments(2)\r\n'
        'WScript.Echo "LINE|" & WScript.StdIn.ReadLine\r\nWScript.StdErr.WriteLine "to-stderr"\r\nWScript.Quit 3\r\n', encoding="ascii", newline="")
    return folder


def _download(lab, saved, ini=None, inbox=None, **kw):
    ini, inbox = ini or str(lab / "x.ini"), inbox or str(lab)
    return _powershell(f". '{lab / 'sap_credential.ps1'}'; $c = 0; [SolBox.SapCred]::RunSapDownload(${saved}, '{ini}', '{inbox}', [ref]$c); \"CODE|$c\"", **kw)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 의 cscript")
def test_only_system32_cscript_runs_the_fixed_script(lab):
    """현재 폴더와 PATH 맨 앞에 가짜 cscript.exe·cmd.exe 를 두어도 System32 의 것이 뜬다."""
    system32 = Path(os.environ["SystemRoot"]) / "System32"
    for name in ("cscript.exe", "cmd.exe"):
        shutil.copy(system32 / "hostname.exe", lab / name)
    out = _download(lab, "false", cwd=lab, env={**os.environ, "PATH": f"{lab};{os.environ['PATH']}"})
    lines = out.stdout.splitlines()
    host = next(x for x in lines if x.startswith("HOST|")).split("|", 1)[1]
    assert host.casefold() == str(system32 / "cscript.exe").casefold(), (out.stdout, out.stderr)
    assert "ARGS|3|stdin" in lines and "LINE|SAP:" not in out.stdout and "to-stderr" in lines and "CODE|3" in lines


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell")
def test_other_targets_are_rejected(lab):
    """다른 프로그램을 띄우는 옛 함수가 없고, 경로 인자로 스크립트나 cscript 옵션을 바꾸지 못하며, 정한 스크립트가 없으면 멈춘다."""
    load = f". '{lab / 'sap_credential.ps1'}'; $c = 0; "
    out = _powershell(load + "[SolBox.SapCred]::Run('SolBox/sap', 'cmd.exe', '/d /c more', [ref]$c)")
    assert out.returncode != 0 and "Run" in out.stderr and "SAP:" not in out.stdout
    out = _powershell(load + "[SolBox.SapCred]::RunSapDownload($true, 'cmd.exe', '/d /c more', 'x', [ref]$c)")
    assert out.returncode != 0 and "SAP:" not in out.stdout
    for ini, inbox in ((r'C:\x" "C:\other.vbs', None), (None, r'C:\x" //E:JScript "y'), ("//E:JScript", None), (None, "//H:WScript"), ("x.ini", None)):
        out = _download(lab, "false", ini, inbox)
        assert "LINE|" not in out.stdout and "Afullpathwithoutquotes" in re.sub(r"\s", "", out.stderr), (ini, inbox, out.stdout, out.stderr)
    (lab / "sap_download.vbs").rename(lab / "other.vbs")
    out = _download(lab, "false")
    assert "LINE|" not in out.stdout and "sap_download.vbsismissing" in re.sub(r"\s", "", out.stderr), (out.stdout, out.stderr)


@pytest.mark.skipif(sys.platform != "win32", reason="진짜 Windows 자격 증명 관리자")
def test_saved_account_reaches_only_the_fixed_script(lab):
    if wincred.read(sap_account.TARGET) is not None:
        pytest.skip("이 PC 에 저장된 SAP 계정이 있어 건드리지 않는다")
    try:
        wincred.write(sap_account.TARGET, FAKE_USER, FAKE_PW)
        want = "SAP:" + "|".join("".join(f"{ord(c):04X}" for c in v) for v in (FAKE_USER, FAKE_PW))
        out = _download(lab, "true")
        assert want in out.stdout, (out.stdout, out.stderr)
        assert want not in _download(lab, "false").stdout
    finally:
        wincred.delete(sap_account.TARGET)


# ---- 받기 작업이 다른 Windows 계정으로 돌 때 ----


@pytest.fixture
def me(monkeypatch):
    monkeypatch.setattr(wincred, "account", lambda: "TESTPC\\server")
    monkeypatch.setenv("COMPUTERNAME", "TESTPC")


def test_card_says_when_the_pipeline_file_was_used(admin_client, vault, here, me, settings):
    _ran(settings, "TESTPC", "TESTPC\\other", "P")  # 다른 계정이어도 SAP 에 로그인하지 않았으니 할 일이 없다
    page = admin_client.get("/admin/system").text
    assert 'id="sap-shared"' in page and "이 계정은 쓰지 않았어요" in page and "sap-other-run" not in page


def _ran(settings, pc, user, saved, at="2026-12-24 14:35:02"):
    folder = dept_inbox.inbox_dir(settings)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / dept_inbox.ACCOUNT_FILE).write_text(f"{at}|{pc}|{user}|{saved}", encoding="utf-8-sig")


def test_card_is_quiet_when_the_job_runs_as_the_same_account(admin_client, vault, here, me, settings):
    page = admin_client.get("/admin/system").text
    assert "sap-other-run" not in page and "sap-shared" not in page  # 아직 돈 적 없음
    _ran(settings, "testpc", "TestPC\\Server", 0)  # 대소문자는 가리지 않는다
    page = admin_client.get("/admin/system").text
    assert "sap-other-run" not in page and "TESTPC\\server" in page


def test_card_says_why_the_saved_account_is_not_used(admin_client, vault, here, me, settings):
    _post(admin_client, sap_user=FAKE_USER, sap_password=FAKE_PW)
    _ran(settings, "TESTPC", "TESTPC\\other", 0)
    page = admin_client.get("/admin/system").text
    note = page.split('id="sap-other-run"')[1].split("</div>")[0]
    assert "이 PC의 다른 Windows 계정 <b>TESTPC\\other</b>" in note and "그 작업이 쓸 수 없어요" in note
    assert "저장한 SAP 계정이 없어요" in note and "sap_account.ps1 -Save" in note and "저장됨" in page
    _ran(settings, "OTHERPC", "OTHERPC\\<b>x", 1)  # 다른 PC, 그 계정에 따로 저장함. 파일의 글은 그대로 그리지 않는다
    note = admin_client.get("/admin/system").text.split('id="sap-other-run"')[1].split("</div>")[0]
    assert "다른 PC(<b>OTHERPC</b>)" in note and "&lt;b&gt;x" in note and "따로 저장한 SAP 계정을 써요" in note and "-Save" not in note


@pytest.mark.parametrize("text", ["", "2026-12-24", "a|b", "2026-12-24 14:35:02||x|1", "2026-12-24 14:35:02|PC||1", "a|b|c|1|e"])
def test_broken_account_file_is_ignored(tmp_path, text):
    (tmp_path / dept_inbox.ACCOUNT_FILE).write_text(text, encoding="utf-8")
    assert dept_inbox.read_sync_account(tmp_path) is None and dept_inbox.read_sync_account(tmp_path / "none") is None


def test_download_log_names_the_windows_account():
    sync = (ROOT / "scripts" / "sap_sync.ps1").read_text(encoding="utf-8-sig")
    vbs = (ROOT / "scripts" / "sap_download.vbs").read_text(encoding="ascii")
    match = re.search(r"\$noAccount = \$why -match '\^([^']+)'", sync).group(1)
    assert f'Fail "{match} ' in vbs  # VBS 의 글이 바뀌면 까닭 안내도 끊긴다
    assert f'"{dept_inbox.ACCOUNT_FILE}"' in sync and "Windows 계정($who)에 저장된 SAP 계정이 없어요" in sync


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 계정 이름")
def test_account_name_matches_powershell():
    out = _powershell("[System.Security.Principal.WindowsIdentity]::GetCurrent().Name")
    assert wincred.account().casefold() == out.stdout.strip().casefold() != ""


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
        out = _powershell(f". '{ROOT / 'scripts' / 'sap_credential.ps1'}'; [SolBox.SapCred]::WrittenAt('{target}') -ne $null")
        assert "True" in out.stdout, (out.stdout, out.stderr)
    finally:
        wincred.delete(target)
    assert wincred.read(target) is None

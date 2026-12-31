from pathlib import Path

import pytest

SCRIPTS = sorted((Path(__file__).parent.parent / "scripts").glob("*.ps1"))


def test_scripts_exist():
    assert {p.name for p in SCRIPTS} == {"run_server.ps1", "server_control.ps1", "install_autostart.ps1", "open_firewall.ps1", "sap_sync.ps1", "install_sap_sync.ps1",
                                          "sap_credential.ps1", "sap_account.ps1"}


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.name)
def test_ps1_is_utf8_with_bom_and_clean(path):
    data = path.read_bytes()
    # Windows PowerShell 5.1 은 BOM 이 없으면 한글을 시스템 코드 페이지로 잘못 읽는다.
    assert data.startswith(b"\xef\xbb\xbf")
    text = data[3:].decode("utf-8")
    assert "﻿" not in text
    bad = [c for c in text if (ord(c) < 32 and c not in "\r\n") or 127 <= ord(c) <= 159]
    assert not bad, f"탭·제어 문자가 있습니다: {bad[:5]!r}"
    assert "Linux에서 작성되어 실행 검증이 되지 않았습니다" in text
    assert "$ErrorActionPreference = \"Stop\"" in text


def test_gitattributes_forces_crlf_for_ps1():
    attrs = (Path(__file__).parent.parent / ".gitattributes").read_text(encoding="utf-8")
    assert "*.ps1 text eol=crlf" in attrs


def test_remove_paths_do_not_throw():
    root = Path(__file__).parent.parent / "scripts"
    auto = (root / "install_autostart.ps1").read_text(encoding="utf-8-sig")
    assert "Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue" in auto
    fw = (root / "open_firewall.ps1").read_text(encoding="utf-8-sig")
    assert "ValidateRange(1, 65535)" in fw


def test_firewall_port_is_optional_only_with_remove():
    fw = (Path(__file__).parent.parent / "scripts" / "open_firewall.ps1").read_text(encoding="utf-8-sig")
    assert "Mandatory" not in fw
    assert '-not $Remove -and -not $PSBoundParameters.ContainsKey("Port")' in fw


def test_run_server_has_log_dir_and_rotation():
    run = (Path(__file__).parent.parent / "scripts" / "run_server.ps1").read_text(encoding="utf-8-sig")
    assert '[string]$LogDir = ""' in run
    assert '(Get-Item $logFile).Length -gt 10MB' in run
    assert 'Move-Item -Force -Path $logFile -Destination "$logFile.1"' in run


def test_autostart_can_start_at_boot_without_logon():
    """재부팅 뒤 로그온하지 않아도 서버가 켜지는 등록 방법이 있어야 한다 (로그온 트리거만 있으면 재부팅마다 직접 켜야 한다)."""
    auto = (Path(__file__).parent.parent / "scripts" / "install_autostart.ps1").read_text(encoding="utf-8-sig")
    assert "[switch]$AtStartup" in auto
    assert "New-ScheduledTaskTrigger -AtStartup" in auto
    # 로그온 여부와 관계없이 실행 = 계정 비밀번호로 등록 (Interactive 주체가 아니다)
    assert "-User $runAs -Password $plain" in auto
    assert "Get-Credential" in auto
    # 이미 돌고 있으면 두 번째를 띄우지 않는다 (같은 포트)
    assert "-MultipleInstances IgnoreNew" in auto
    # 기본(로그온 때 시작)은 그대로 둔다
    assert "New-ScheduledTaskTrigger -AtLogOn -User $user" in auto


def test_scheduled_task_calls_stop_on_error():
    # 작업 스케줄러 명령은 모듈 함수라 $ErrorActionPreference 가 닿지 않는다: 회사 PC 에서 "액세스가 거부되었습니다" 뒤에도
    # "등록했습니다" 를 찍었다 (2026-12-10). 바꾸는 호출마다 -ErrorAction Stop 을 직접 붙인다.
    import re

    text = (Path(__file__).parent.parent / "scripts" / "install_autostart.ps1").read_bytes()[3:].decode("utf-8")
    # 백틱으로 이어진 줄을 한 줄로 붙인 뒤, 주석이 아닌 호출 줄만 본다
    joined = re.sub(r"`\r?\n", " ", text)
    calls = re.findall(r"(?m)^[ ]*(?:Un)?[Rr]egister-ScheduledTask -TaskName[^\r\n]*", joined)
    assert len(calls) == 3
    for call in calls:
        assert "-ErrorAction Stop" in call, call
    assert "Fail-Register $_" in text


ROOT = Path(__file__).parent.parent


def test_sap_download_vbs_is_ascii_crlf_attr():
    """cscript 는 BOM 없는 파일을 ANSI 로 읽는다: VBS 는 ASCII 만 (2026-12-10 SAP 자동 받기)."""
    vbs = (ROOT / "scripts" / "sap_download.vbs").read_bytes()
    vbs.decode("ascii")
    text = vbs.decode("ascii")
    assert "/nzpse0001" in text and "Option Explicit" in text
    assert 'tmpPath = fso.BuildPath(OUTDIR, "." & fname)' in text  # 다 쓴 뒤에 이름을 바꾼다 (서버는 점 이름을 건너뛴다)
    assert "*.vbs text eol=crlf" in (ROOT / ".gitattributes").read_text(encoding="utf-8")


def test_sap_config_sample_has_no_secret_and_is_ignored():
    raw = (ROOT / "scripts" / "sap-config.sample.ini").read_bytes()
    assert raw.startswith(b"\xff\xfe")  # VBS 가 유니코드(UTF-16)로 읽는다
    text = raw[2:].decode("utf-16-le")
    keys = dict(line.split("=", 1) for line in text.splitlines() if line and not line.startswith("#"))
    assert keys == {"CONN": "CHANGE_ME", "USERID": "CHANGE_ME", "PASSWD": "", "LANGU": "KO"}
    assert "sap-config.ini" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "*.ini binary" in (ROOT / ".gitattributes").read_text(encoding="utf-8")


def test_sap_sync_writes_status_the_server_reads():
    from app.dept_inbox import STATUS_FILE

    sync = (ROOT / "scripts" / "sap_sync.ps1").read_text(encoding="utf-8-sig")
    assert f'"{STATUS_FILE}"' in sync
    assert '"$(Get-Date -Format \'yyyy-MM-dd HH:mm:ss\')|$kind|$one"' in sync
    assert 'Join-Path $repo "data\\dept_inbox"' in sync  # config 를 비웠을 때 서버의 기본 받는 폴더와 같다
    assert "ntfy" not in sync  # 바깥 서비스로 보내지 않는다


def test_sap_task_is_interactive_and_stops_on_error():
    import re

    text = (ROOT / "scripts" / "install_sap_sync.ps1").read_text(encoding="utf-8-sig")
    assert "-LogonType Interactive" in text  # SAP GUI 는 로그온한 바탕화면이 있어야 한다
    assert '[string]$Day = "Thursday"' in text
    joined = re.sub(r"`\r?\n", " ", text)
    calls = re.findall(r"(?m)^[ ]*(?:Un)?[Rr]egister-ScheduledTask -TaskName[^\r\n]*", joined)
    assert len(calls) == 2
    for call in calls:
        assert "-ErrorAction Stop" in call, call


def test_sap_install_guide_leaves_the_password_empty():
    """설정 파일에는 연결 이름만 적고, 아이디·비밀번호는 저장한 계정을 쓴다. 비워 두어도 받기가 도는지는 받는 스크립트의 조건으로 본다."""
    text = (ROOT / "scripts" / "install_sap_sync.ps1").read_text(encoding="utf-8-sig")
    assert "CONN 만 채우고 USERID·PASSWD 는 비워 두세요" in text and "관리 > 시스템" in text and "PASSWD 를 채우" not in text
    vbs = (ROOT / "scripts" / "sap_download.vbs").read_text(encoding="utf-8-sig")
    assert 'If CONN = "" Or (USERID = "" And PASSWD <> "") Then' in vbs  # 둘 다 비어 있으면 통과한다
    assert 'If WScript.Arguments(2) = "stdin" Then ReadSavedAccount' in vbs

"""SAP 받기가 영업기회 파이프라인이 받은 엑셀을 같이 쓰는 길 (2026-12-31). PowerShell 이 있는 곳(Windows, 리눅스 pwsh)에서 실제로 돌린다."""
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import dept_inbox

ROOT = Path(__file__).parent.parent
SHELL = shutil.which("powershell") or shutil.which("pwsh")
needs_shell = pytest.mark.skipif(SHELL is None, reason="PowerShell 이 없는 곳")


class Lab:
    """스크립트 사본. SAP 받기 쪽 파일은 불리면 자국을 남기는 가짜다."""

    def __init__(self, root: Path):
        self.scripts, self.pipe, self.inbox = root / "scripts", root / "pipe 파이프", root / "inbox"
        self.scripts.mkdir()
        self.pipe.mkdir()
        shutil.copy(ROOT / "scripts" / "sap_sync.ps1", self.scripts)
        (self.scripts / "sap_credential.ps1").write_text('throw "SAP-LOGIN-TRIED"', encoding="utf-8")

    def args(self, wait=0, pipe=None):
        cmd = [SHELL, "-NoProfile"] + (["-ExecutionPolicy", "Bypass"] if sys.platform == "win32" else [])
        return cmd + ["-File", str(self.scripts / "sap_sync.ps1"), "-InboxDir", str(self.inbox), "-PipelineDir", str(pipe or self.pipe),
                      "-WaitMinutes", str(wait), "-PollSeconds", "1"]

    def run(self, **kw):
        r = subprocess.run(self.args(**kw), capture_output=True, timeout=120)
        st = dept_inbox.read_sync_status(self.inbox)
        assert (r.returncode == 0) == st["ok"], (st, r.stdout, r.stderr)
        assert "SAP-LOGIN-TRIED" not in self.log()  # 어느 경우에도 SAP 쪽으로 넘어가지 않는다
        assert dept_inbox.read_sync_account(self.inbox)["shared"] is True
        return st

    def log(self):
        return (self.inbox / "sap-sync.log").read_text(encoding="utf-8-sig")

    def file(self, label="12월5주차", data=b"excel", day=None, age_s=60):
        day = day or datetime.now()
        p = self.pipe / f"{label}_{day:%Y%m%d}.xlsx"
        p.write_bytes(data)
        t = (day - timedelta(seconds=age_s)).timestamp()
        os.utime(p, (t, t))
        return p

    def taken(self):
        return sorted(p.name for p in self.inbox.iterdir() if p.suffix == ".xlsx")


@pytest.fixture
def lab(tmp_path):
    return Lab(tmp_path)


@pytest.fixture(autouse=True)
def not_at_midnight():
    now = datetime.now()
    if now.hour == 0 and now.minute < 5 or now.hour == 23 and now.minute > 55:
        pytest.skip("자정 앞뒤에는 '오늘'이 바뀐다")


@needs_shell
def test_copies_todays_newest_excel_once(lab):
    lab.file("옛것", b"old", age_s=240)
    src = lab.file("12월5주차", b"new", age_s=60)
    before = (src.read_bytes(), src.stat().st_mtime)
    st = lab.run()
    assert st["ok"] and src.name in st["message"] and "1분 안에" in st["message"]
    names = lab.taken()
    assert len(names) == 1 and names[0].startswith("ZPSE0001_") and (lab.inbox / names[0]).read_bytes() == b"new"
    assert (src.read_bytes(), src.stat().st_mtime) == before  # 원본은 그대로
    (lab.inbox / names[0]).unlink()  # 서버가 가져갔다
    assert "다시 넣지 않았어요" in lab.run()["message"] and lab.taken() == []
    lab.file("12월5주차", b"fixed")  # 파이프라인이 다시 받아 내용이 바뀌었으면 가져온다
    assert lab.run()["ok"] and len(lab.taken()) == 1


@needs_shell
def test_picks_dated_name_first_then_newest(lab):
    """이름이 오늘 날짜로 끝나는 것이 먼저, 없으면 가장 새 것. 무엇을 골랐는지 기록에 남긴다."""
    other = lab.pipe / "SAP 내려받기.xlsx"
    other.write_bytes(b"plain")
    dated = lab.file(data=b"dated", age_s=120)  # 더 오래됐어도 먼저
    st = lab.run()
    assert st["ok"] and dated.name in st["message"] and "오늘 엑셀 2개 가운데 이름이 오늘 날짜로 끝나는" in lab.log()
    assert [(lab.inbox / n).read_bytes() for n in lab.taken()] == [b"dated"]
    dated.unlink()
    older = lab.pipe / "먼저 받은 것.xlsx"
    older.write_bytes(b"older")
    t = (datetime.now() - timedelta(seconds=200)).timestamp()
    os.utime(older, (t, t))
    st = lab.run()
    assert st["ok"] and other.name in st["message"] and "오늘 엑셀 2개 가운데 가장 새 것" in lab.log()
    assert b"plain" in [(lab.inbox / n).read_bytes() for n in lab.taken()]


@needs_shell
def test_no_file_today_fails_without_sap_login(lab):
    lab.file(day=datetime.now() - timedelta(days=7))  # 지난주 것
    (lab.pipe / f"~$12월5주차_{datetime.now():%Y%m%d}.xlsx").write_bytes(b"x")
    (lab.pipe / f".12월5주차_{datetime.now():%Y%m%d}.xlsx").write_bytes(b"x")
    st = lab.run()
    assert not st["ok"] and "파이프라인도 오늘 못 받음" in st["message"] and "로그인하지 않았어요" in st["message"] and lab.taken() == []


@needs_shell
def test_missing_or_empty_is_never_a_reason_to_log_in(lab):
    st = lab.run(pipe=lab.pipe / "없는 폴더")
    assert not st["ok"] and "읽지 못했어요" in st["message"]
    lab.file(data=b"")
    st = lab.run()
    assert not st["ok"] and "아직 쓰는 중" in st["message"] and lab.taken() == []


@needs_shell
def test_waits_until_the_pipeline_finishes(lab):
    lab.inbox.mkdir()
    job = subprocess.Popen(lab.args(wait=1), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.monotonic() + 60
    while "못 받음" not in (lab.log() if (lab.inbox / "sap-sync.log").is_file() else ""):
        assert time.monotonic() < end and job.poll() is None
        time.sleep(0.2)
    src = lab.file(data=b"a")
    for n in range(4):  # 쓰는 중: 크기가 계속 는다
        time.sleep(0.5)
        with src.open("ab") as f:
            f.write(b"b" * 1000)
        assert lab.taken() == []
    assert job.wait(60) == 0
    assert [(lab.inbox / n).stat().st_size for n in lab.taken()] == [4001]


@needs_shell
@pytest.mark.skipif(sys.platform != "win32", reason="Windows 의 파일 잠금과 폴더 권한")
def test_locked_file_and_denied_folder_on_windows(lab):
    src = lab.file()
    hold = subprocess.Popen([SHELL, "-NoProfile", "-Command", f"$f = [IO.File]::Open('{src}', 'Open', 'ReadWrite', 'Read'); 'held'; Start-Sleep 60"], stdout=subprocess.PIPE)
    try:
        assert b"held" in hold.stdout.readline()
        st = lab.run()
        assert not st["ok"] and "다른 프로그램이 잡고 있어요" in st["message"] and lab.taken() == []
    finally:
        hold.kill()
        hold.wait()
        hold.stdout.close()
    who = subprocess.run(["whoami"], capture_output=True, text=True).stdout.strip()
    subprocess.run(["icacls", str(lab.pipe), "/deny", f"{who}:(OI)(CI)(RX)"], check=True, capture_output=True)
    try:
        st = lab.run()
        assert not st["ok"] and "읽지 못했어요" in st["message"]
    finally:
        subprocess.run(["icacls", str(lab.pipe), "/remove:d", who], check=True, capture_output=True)
    assert lab.run()["ok"]


def test_direct_login_only_without_the_pipeline():
    """직접 받기(저장한 계정 읽기·SAP 로그인)는 파이프라인이 없다고 확인한 뒤에만 온다."""
    text = (ROOT / "scripts" / "sap_sync.ps1").read_text(encoding="utf-8-sig")
    gate = text.index("if (-not (NoPipelineHere)) { UsePipelineFile; return }")
    assert gate < text.index('"sap_credential.ps1")') and gate < text.index("RunSapDownload(") and text.count("RunSapDownload(") == 1
    install = (ROOT / "scripts" / "install_sap_sync.ps1").read_text(encoding="utf-8-sig")
    assert '[string]$At = "14:30"' in install and "-PipelineDir" in install

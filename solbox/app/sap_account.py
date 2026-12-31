"""SAP 계정 저장 (2026-12-23 사용자 요청): 본부 영업기회를 SAP 에서 직접 받는 작업(`scripts/sap_sync.ps1`)이 로그인할 때 쓰는 아이디·비밀번호.
영업기회 파이프라인 앱이 있는 PC 는 그 앱이 받은 엑셀을 같이 써서 이 값을 쓰지 않는다 (2026-12-31).

- 두는 곳은 **이 PC 의 Windows 자격 증명 관리자**(`SolBox/sap`) 하나다. 솔박스 DB·백업·로그·명령줄·오류 글에 남기지 않는다.
- 화면(관리 › 시스템 "SAP 계정")은 저장 여부와 바꾼 때만 보인다. 비밀번호를 다시 보여 주는 길은 없다.
- PC 마다 그 PC 에서 저장한다: 웹에서는 솔박스가 도는 PC 에서 연 화면(`on_this_pc`)만 받는다. 비밀번호가 망을 지나지 않고,
  다른 PC 의 것이 서버에 모이지 않는다. SAP 를 받는 다른 PC 는 `scripts/sap_account.ps1` 로 저장한다.
- 옛 `sap-config.ini` 의 PASSWD 는 자격 증명 관리자에 넣고 다시 읽어 확인한 뒤에만 비운다 (다른 줄은 그대로)."""
from __future__ import annotations

import getpass
import ipaddress
import logging
import os
import re
from datetime import datetime
from pathlib import Path

from app import wincred

log = logging.getLogger(__name__)

TARGET = "SolBox/sap"  # scripts/sap_credential.ps1 의 $SapCredTarget 과 같다
USER_MAX, PASSWORD_MAX = 40, 40  # SAP 비밀번호는 40자까지
INI_PATH = Path(__file__).resolve().parent.parent / "sap-config.ini"  # scripts/sap_sync.ps1 의 기본 설정 파일과 같은 곳
_LINE = re.compile(r"(?im)^([ \t]*(PASSWD|USERID)[ \t]*=)([^\r\n]*)")


class SapAccountError(Exception):
    """저장하지 못한 이유. `code` 는 알림 코드(app/notices.py). 값은 넣지 않는다."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def on_this_pc(scope) -> bool:
    """요청이 솔박스가 도는 PC 자신에게서 왔는가: 루프백이거나, 받은 주소와 보낸 주소가 같다 (자기 주소로 연 화면)."""
    try:
        client = ipaddress.ip_address((scope.get("client") or ("",))[0])
        server = str((scope.get("server") or ("",))[0])
    except ValueError:
        return False
    client = getattr(client, "ipv4_mapped", None) or client
    if client.is_loopback:
        return True
    try:
        here = ipaddress.ip_address(server)
    except ValueError:
        return False
    return client == (getattr(here, "ipv4_mapped", None) or here)


# ---------- 옛 설정 파일 (sap-config.ini) ----------


def _decode(raw: bytes) -> tuple[str, str, bytes] | None:
    """(글, 인코딩, BOM). VBS 는 UTF-16 LE 로 읽지만 잘못 저장한 파일의 비밀번호도 찾아 비운다."""
    for bom, enc in ((b"\xff\xfe", "utf-16-le"), (b"\xef\xbb\xbf", "utf-8")):
        if raw.startswith(bom):
            tries, body = (enc,), raw[len(bom):]
            break
    else:
        bom, body, tries = b"", raw, ("utf-16-le",) if b"\x00" in raw else ("utf-8", "cp949")
    for enc in tries:
        try:
            return body.decode(enc), enc, bom
        except UnicodeDecodeError:
            continue
    return None


def _file_values(path: Path) -> dict[str, str]:
    """{"USERID", "PASSWD"} 가운데 채워진 것. 파일이 없거나 못 읽으면 빈 dict. 값은 화면·로그로 내보내지 않는다."""
    try:
        found = _decode(path.read_bytes())
    except OSError:
        return {}
    return {m[1].upper(): m[2].strip() for m in _LINE.findall(found[0]) if m[2].strip()} if found else {}


def _blank_password(path: Path) -> bool:
    """설정 파일의 PASSWD 값만 비운다 (제자리에 덮어써 권한을 그대로 둔다). 비울 것이 없거나 비웠으면 True."""
    if "PASSWD" not in _file_values(path):
        return True
    try:
        text, enc, bom = _decode(path.read_bytes())
        clean = bom + _LINE.sub(lambda m: m[1] if m[2].upper() == "PASSWD" else m[0], text).encode(enc)
        with path.open("r+b") as f:
            f.write(clean)
            f.truncate()
    except (OSError, UnicodeEncodeError):
        return False
    return "PASSWD" not in _file_values(path)


# ---------- 화면이 쓰는 것 ----------


def status(last_run: dict | None = None) -> dict:
    """화면에 보일 것만: 저장 여부·바꾼 때·설정 파일에 비밀번호가 남았는지. 아이디·비밀번호는 넣지 않는다.
    `last_run` 은 SAP 받기 작업이 마지막으로 돈 PC·계정(dept_inbox.read_sync_account): 여기와 다르면 `other_run` 으로 알린다.
    `shared` = 마지막 받기가 영업기회 파이프라인이 받은 엑셀을 같이 써서 SAP 계정을 쓰지 않았다."""
    out = {"supported": wincred.available(), "saved": False, "changed_at": None, "error": False, "plain_in_file": "PASSWD" in _file_values(INI_PATH),
           "windows_user": _windows_user(), "other_run": _other_run(last_run),
           "shared": bool(last_run and last_run["shared"])}
    try:
        cred = wincred.read(TARGET)
    except wincred.CredError:
        return {**out, "error": True}
    if cred is not None:
        out.update(saved=True, changed_at=cred.written_at)
    return out


def _other_run(run: dict | None) -> dict | None:
    """받기 작업이 이 화면과 다른 PC·Windows 계정으로 돌았으면 그 정보와 `same_pc`. 같거나 모르면 None.
    자격 증명 관리자는 계정마다 따로라, 다르면 여기서 저장한 값을 그 작업이 찾지 못한다."""
    me, pc = wincred.account(), os.environ.get("COMPUTERNAME", "")
    if not run or run["shared"] or not me or not pc:
        return None
    same_pc = run["pc"].casefold() == pc.casefold()
    return None if same_pc and run["user"].casefold() == me.casefold() else {**run, "same_pc": same_pc}


def _windows_user() -> str:
    try:
        return wincred.account() or getpass.getuser()
    except Exception:  # noqa: BLE001  (계정 이름을 못 읽어도 화면은 뜬다)
        return ""


def _bad(value: str, limit: int) -> bool:
    return not value or len(value) > limit or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value)


def _saved_user() -> str:
    cred = wincred.read(TARGET)
    return cred.user if cred is not None else ""


def save(user: str, password: str, by: int) -> str:
    """저장하거나 바꾼다. 아이디를 비우면 저장된 아이디(없으면 설정 파일의 USERID)를 그대로 쓴다. 알림 코드를 돌려준다.
    넣은 뒤 다시 읽어 같을 때만 설정 파일의 비밀번호를 비운다."""
    if not wincred.available():
        raise SapAccountError("sap_not_windows")
    try:
        user = user.strip() or _saved_user() or _file_values(INI_PATH).get("USERID", "")
        if _bad(user, USER_MAX) or _bad(password, PASSWORD_MAX):
            raise SapAccountError("sap_bad_input")
        wincred.write(TARGET, user, password)
        back = wincred.read(TARGET)
    except wincred.CredError as e:
        log.warning("SAP 계정을 저장하지 못함 (Windows 오류 %s)", e.code)
        raise SapAccountError("sap_store_failed") from None
    if back is None or back.user != user or back.blob != password.encode("utf-16-le"):
        log.warning("SAP 계정을 저장했지만 다시 읽은 값이 다름")
        raise SapAccountError("sap_store_failed")
    log.info("SAP 계정을 저장함 (사용자 번호 %s, %s)", by, datetime.now().isoformat(timespec="seconds"))
    had_plain = "PASSWD" in _file_values(INI_PATH)
    if not had_plain:
        return "sap_saved"
    return "sap_saved_cleared" if _blank_password(INI_PATH) else "sap_saved_file_left"


def move_from_file(by: int) -> str:
    """설정 파일에 글자로 있던 비밀번호를 옮기고 파일에서는 비운다. 이미 저장한 계정이 있으면 덮어쓰지 않고 파일만 비운다."""
    values = _file_values(INI_PATH)
    if "PASSWD" not in values:
        raise SapAccountError("sap_nothing_to_move")
    try:
        already = wincred.read(TARGET) is not None
    except wincred.CredError:
        raise SapAccountError("sap_store_failed") from None
    if already:
        return "sap_file_cleared" if _blank_password(INI_PATH) else "sap_saved_file_left"
    return save(values.get("USERID", ""), values["PASSWD"], by)


def clear(by: int) -> str:
    """저장한 계정을 지운다. 그 뒤 SAP 받기는 로그인된 SAP 창을 쓴다."""
    try:
        existed = wincred.delete(TARGET)
    except wincred.CredError as e:
        log.warning("SAP 계정을 지우지 못함 (Windows 오류 %s)", e.code)
        raise SapAccountError("sap_store_failed") from None
    log.info("SAP 계정을 지움 (사용자 번호 %s)", by)
    return "sap_cleared" if existed else "sap_nothing_saved"

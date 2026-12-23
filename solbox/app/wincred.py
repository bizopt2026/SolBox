"""Windows 자격 증명 관리자(일반 자격 증명) 읽기·쓰기·지우기. 비밀값을 파일·DB 에 두지 않으려고 쓴다.

- 값은 이 프로세스를 돌리는 **Windows 계정**의 보관함에만 있다: 다른 계정·다른 PC 에서는 읽지 못한다 (로밍하지 않게 LOCAL_MACHINE 으로 저장).
- Windows 가 아니면 `available()` 이 False 이고 읽기는 None, 쓰기·지우기는 `CredError`.
- 오류 글에는 Windows 오류 번호만 넣는다 (비밀값·아이디를 넣지 않는다).
`account()` 는 이 프로세스를 돌리는 계정 이름(`도메인\\이름`)이다.
쓰는 곳: 명함 수신함 토큰(`app/card_inbox.py`), SAP 계정(`app/sap_account.py`). PowerShell 쪽 같은 일은 `scripts/sap_credential.ps1`."""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

GENERIC = 1  # CRED_TYPE_GENERIC
LOCAL_MACHINE = 2  # CRED_PERSIST_LOCAL_MACHINE: 이 PC 의 이 계정에만 (도메인으로 로밍하지 않는다)
NOT_FOUND = 1168  # ERROR_NOT_FOUND
MAX_BLOB = 2560  # CRED_MAX_CREDENTIAL_BLOB_SIZE


class CredError(Exception):
    """자격 증명 관리자를 쓸 수 없다. `code` 는 Windows 오류 번호 (없으면 0)."""

    def __init__(self, code: int = 0):
        super().__init__(f"Windows 자격 증명 관리자 오류 {code}")
        self.code = code


@dataclass(frozen=True)
class Credential:
    user: str = field(repr=False)
    blob: bytes = field(repr=False)  # 로그·오류 글에 찍히지 않게
    written_at: datetime | None = None


def available() -> bool:
    return sys.platform == "win32"


def _api():
    import ctypes
    from ctypes import wintypes

    class FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

    class CREDENTIALW(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
            ("LastWritten", FILETIME), ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
            ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
        ]

    return ctypes, ctypes.WinDLL("advapi32", use_last_error=True), CREDENTIALW


def account() -> str:
    """이 프로세스를 돌리는 Windows 계정 `도메인\\이름` (PowerShell 의 WindowsIdentity 이름과 같은 꼴). Windows 가 아니거나 못 읽으면 빈 글."""
    if not available():
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        size = wintypes.ULONG(512)
        buf = ctypes.create_unicode_buffer(size.value)
        ok = ctypes.WinDLL("secur32").GetUserNameExW(2, buf, ctypes.byref(size))  # 2 = NameSamCompatible
        return buf.value if ok & 0xFF else ""  # BOOLEAN(1바이트)
    except (OSError, AttributeError, ValueError):
        return ""


def read(target: str) -> Credential | None:
    """저장된 값. 없거나 Windows 가 아니면 None, 그 밖의 문제는 CredError."""
    if not available():
        return None
    try:
        ctypes, advapi, CREDENTIALW = _api()
        cred = ctypes.POINTER(CREDENTIALW)()
        if not advapi.CredReadW(target, GENERIC, 0, ctypes.byref(cred)):
            code = ctypes.get_last_error()
            if code == NOT_FOUND:
                return None
            raise CredError(code)
        try:
            c = cred.contents
            blob = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize) if c.CredentialBlobSize else b""
            ticks = (c.LastWritten.dwHighDateTime << 32) | c.LastWritten.dwLowDateTime
            return Credential(c.UserName or "", blob, _filetime(ticks))
        finally:
            advapi.CredFree(cred)
    except (OSError, AttributeError, ValueError):
        raise CredError() from None


def write(target: str, user: str, secret: str) -> None:
    """저장하거나 덮어쓴다. 암호는 자격 증명 관리자 화면·cmdkey 와 같은 UTF-16LE."""
    if not available():
        raise CredError()
    blob = secret.encode("utf-16-le")
    if not blob or len(blob) > MAX_BLOB:
        raise CredError()
    try:
        ctypes, advapi, CREDENTIALW = _api()
        buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        cred = CREDENTIALW(Type=GENERIC, TargetName=target, UserName=user, Persist=LOCAL_MACHINE, CredentialBlobSize=len(blob),
                           CredentialBlob=ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
        try:
            if not advapi.CredWriteW(ctypes.byref(cred), 0):
                raise CredError(ctypes.get_last_error())
        finally:
            ctypes.memset(buf, 0, len(blob))
    except (OSError, AttributeError, ValueError):
        raise CredError() from None


def delete(target: str) -> bool:
    """지운다. 원래 없었으면 False."""
    if not available():
        raise CredError()
    try:
        ctypes, advapi, _ = _api()
        if advapi.CredDeleteW(target, GENERIC, 0):
            return True
        code = ctypes.get_last_error()
    except (OSError, AttributeError, ValueError):
        raise CredError() from None
    if code == NOT_FOUND:
        return False
    raise CredError(code)


def _filetime(ticks: int) -> datetime | None:
    """FILETIME(1601년부터 100나노초) → 이 PC 의 지역 시각."""
    if ticks <= 0:
        return None
    try:
        return (datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=ticks // 10)).astimezone().replace(tzinfo=None)
    except (OverflowError, OSError):
        return None

"""사내망 주소 찾기 (보안팀 2026-12-21): 질문 리서치의 질문은 외부 웹 검색어로 나가고 결과는 모두에게 보이므로,
회사 망 안을 가리키는 주소는 질문에서 받지 않고 결과의 출처·답에서도 빼낸다.

사내망으로 보는 것:
- 사설·루프백·링크 로컬·예약·지정 안 됨·멀티캐스트 IPv4·IPv6 (IPv4 를 품은 IPv6 `::ffff:10.0.0.1` 도)
- 숫자 IP 변형: `2130706433`(정수), `0x7f000001`(16진), `0177.0.0.1`(8진), `127.1`·`10.1.2`(줄인 꼴) — 브라우저·HTTP 라이브러리가 IPv4 로 읽는 꼴
- 점 없는 호스트: `http://sapprd:8000`, `http://intranet/`, `sapprd:8000` (공개 인터넷 이름에는 점이 있다)
- localhost 와 사내 전용 이름 (`.local`·`.lan`·`.internal`·`.intranet`·`.corp`·`.localdomain`·`home.arpa`)
- 설정 `research_internal_domains` 의 도메인과 그 하위 도메인

글 속의 십진 소수(`10.5%`)처럼 IP 가 아닐 수도 있는 꼴은 주소 자리(`//` 뒤, `:포트` 앞)에 있을 때만 IP 로 읽는다.
단 4마디 점 숫자, 16진·8진 마디가 있는 꼴, `127.` 로 시작하는 줄인 꼴, 8~10자리 정수는 글 속에서도 IP 로 읽는다."""
from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable

_LOCAL_SUFFIX = ("local", "lan", "internal", "intranet", "corp", "localdomain", "home.arpa")
_LOCAL_NAME = re.compile(r"(?<![\w.-])(?:localhost|[\w-]+(?:\.[\w-]+)*\.(?:local|lan|internal|intranet|corp|localdomain|home\.arpa))\.?(?![\w-])", re.I)
# `//` 뒤의 주소 자리 (스킴이 있든 없든): 사용자 정보@ 와 포트를 포함한 덩어리
_AUTHORITY = re.compile(r"//([^\s/?#<>\"'\\]+)")
# 스킴 없는 `호스트:포트` (호스트 3자 이상, 포트 2~5자리)
_HOST_PORT = re.compile(r"(?<![\w.:/@\[-])([A-Za-z0-9][A-Za-z0-9.-]{2,}):(\d{2,5})(?![\w.])")
_BRACKET_V6 = re.compile(r"\[([0-9A-Fa-f:.]+)(?:%[\w.-]+)?\]")
_BARE_V6 = re.compile(r"(?<![\w:.])((?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f.]*)(?:%[\w.-]+)?(?![\w:])")
_NUM_PART = r"(?:0[xX][0-9A-Fa-f]+|[0-9]+)"
_BARE_V4ISH = re.compile(rf"(?<![\w.])({_NUM_PART}(?:\.{_NUM_PART}){{0,3}})(?![\w]|\.[0-9A-Za-z])")


def _part(text: str) -> int | None:
    t = text.lower()
    try:
        if t.startswith("0x"):
            return int(t[2:], 16) if t[2:] else None
        if len(t) > 1 and t.startswith("0"):
            return int(t, 8)
        return int(t, 10)
    except ValueError:
        return None


def loose_ipv4(text: str) -> ipaddress.IPv4Address | None:
    """`inet_aton` 처럼 너그럽게 읽은 IPv4 (`127.1`, `2130706433`, `0x7f000001`, `0177.0.0.1`). IPv4 로 읽히지 않으면 None."""
    pieces = text.split(".")
    if not 1 <= len(pieces) <= 4 or any(not p for p in pieces):
        return None
    nums = [_part(p) for p in pieces]
    if any(n is None or n < 0 for n in nums):
        return None
    *head, last = nums
    if any(n > 255 for n in head) or last >= 1 << (8 * (5 - len(nums))):
        return None
    value = 0
    for n in head:
        value = (value << 8) | n
    value = (value << (8 * (5 - len(nums)))) | last
    return ipaddress.IPv4Address(value)


def _bad_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return _bad_ip(ip.ipv4_mapped)
        if ip.sixtofour is not None and _bad_ip(ip.sixtofour):
            return True
        if ip.is_site_local:
            return True
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified or ip.is_multicast


def _domain_hit(host: str, domains: Iterable[str]) -> str | None:
    for domain in domains:
        d = domain.strip().lower().strip(".")
        if d and (host == d or host.endswith("." + d)):
            return d
    return None


def internal_host(host: str, internal_domains: Iterable[str] = ()) -> bool:
    """주소의 호스트 부분이 사내망을 가리키나 (점 없는 이름·사설 IP·숫자 IP 변형·IPv6·사내 이름·설정 도메인)."""
    h = (host or "").strip().lower()
    if h.startswith("[") and "]" in h:
        h = h[1:h.index("]")]
    h = h.split("%", 1)[0].rstrip(".")
    if not h:
        return False
    if ":" in h:
        try:
            return _bad_ip(ipaddress.IPv6Address(h))
        except ValueError:
            return True  # IPv6 처럼 보이지만 읽히지 않는 호스트는 공개 이름이 아니다
    ip = loose_ipv4(h)
    if ip is not None:
        return _bad_ip(ip)
    if "." not in h:
        return True  # 점 없는 호스트 (sapprd, intranet, localhost)
    if h.endswith(tuple("." + s for s in _LOCAL_SUFFIX)) or h in _LOCAL_SUFFIX:
        return True
    return _domain_hit(h, internal_domains) is not None


def _authority_host(authority: str) -> str:
    """`user@host:port` · `[v6]:port` 에서 호스트만."""
    a = authority.rsplit("@", 1)[-1]
    if a.startswith("["):
        return a[: a.index("]") + 1] if "]" in a else a
    if a.count(":") == 1:
        return a.split(":", 1)[0]
    return a


def find_internal(text: str, internal_domains: Iterable[str] = ()) -> str | None:
    """글 속의 사내망 주소 하나 (없으면 None)."""
    text = str(text or "")
    domains = list(internal_domains)
    for m in _AUTHORITY.finditer(text):
        host = _authority_host(m.group(1))
        if host and internal_host(host, domains):
            return m.group(0)
    for m in _HOST_PORT.finditer(text):
        if m.group(1).isdigit():
            continue  # `1230:45` 같은 숫자:숫자 는 시각·비율로 본다
        if internal_host(m.group(1), domains):
            return m.group(0)
    for m in _BRACKET_V6.finditer(text):
        if internal_host(m.group(1), domains):
            return m.group(0)
    for m in _BARE_V6.finditer(text):
        if not re.search(r"[0-9A-Fa-f]", m.group(1)):
            continue  # 글 속의 `::` 기호
        try:
            ip = ipaddress.IPv6Address(m.group(1))
        except ValueError:
            continue
        if _bad_ip(ip):
            return m.group(0)
    for m in _BARE_V4ISH.finditer(text):
        token = m.group(1)
        parts = token.split(".")
        strict = (
            len(parts) == 4
            or any(p.lower().startswith("0x") or (len(p) > 1 and p.startswith("0")) for p in parts)
            or (len(parts) > 1 and parts[0] == "127")
            or (len(parts) == 1 and 8 <= len(token) <= 10)
        )
        if not strict:
            continue
        ip = loose_ipv4(token)
        if ip is not None and _bad_ip(ip):
            return token
    m = _LOCAL_NAME.search(text)
    if m:
        return m.group(0)
    low = text.lower()
    for domain in domains:
        d = domain.strip().lower().strip(".")
        if d and re.search(r"(?<![\w-])(?:[\w-]+\.)*" + re.escape(d) + r"(?![\w-])", low):
            return d
    return None

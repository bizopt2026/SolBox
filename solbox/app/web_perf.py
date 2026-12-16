"""화면 전달 속도 (2026-12-10 속도 개선): 정적 파일 캐시 헤더와 글 응답 압축.

메뉴를 누를 때마다 브라우저가 app.css·app.js·htmx·글꼴을 서버에 다시 물어(조건부 요청) 첫 화면이 그만큼 늦게 그려졌고,
화면 HTML(40~90KB)·CSS(200KB)를 압축 없이 보냈다. 여기 두 가지가 그것을 덜어 준다.

- `CachedStatic`: 주소에 `?v=<내용 해시>` 가 붙은 파일(`ui.asset_versions`: app.css·app.js·htmx)은 1년 동안 묻지 않고 쓴다
  (내용이 바뀌면 주소가 바뀐다). 글꼴·아이콘·표지 그림은 30일. 그 밖의 파일은 지금처럼 매번 확인한다(`no-cache`).
- `GZipText`: 글 종류(HTML·CSS·JS·JSON·SVG) 응답만 gzip 으로 줄인다. 내려받기 파일(PPT·PDF·ZIP·글 파일 등)은 건드리지 않는다.
  starlette 판마다 다른 `GZipMiddleware` 동작에 기대지 않도록 작게 직접 둔다.
"""
from __future__ import annotations

import gzip
import mimetypes

from starlette.datastructures import Headers, MutableHeaders
from starlette.staticfiles import StaticFiles

VERSIONED_MAX_AGE = 365 * 24 * 3600
LONG_MAX_AGE = 30 * 24 * 3600
# Windows 는 파일 종류를 레지스트리에서 읽어 .woff2 를 모르거나 .js 를 text/plain 으로 줄 때가 있다 (회사 PC).
# 화면에 쓰는 종류는 여기서 정해 둔다 (2026-12-16, Windows 전체 시험).
for _type, _ext in (("font/woff2", ".woff2"), ("text/javascript", ".js"), ("text/css", ".css"), ("image/svg+xml", ".svg")):
    mimetypes.add_type(_type, _ext)

LONG_CACHE_DIRS = ("fonts/", "icons/", "deck_art/", "deck_icons/")  # 내용이 바뀌지 않는 파일들 (바꾸면 파일 이름을 바꾼다)


def static_cache_control(path: str, query: bytes) -> str:
    """정적 파일 한 개의 Cache-Control 값. `path` 는 /static 아래 경로, `query` 는 요청의 질의 문자열."""
    if any(part.startswith(b"v=") and part not in (b"v=", b"v=0") for part in query.split(b"&")):  # v=0 은 해시를 못 구한 파일
        return f"public, max-age={VERSIONED_MAX_AGE}, immutable"
    if path.startswith(LONG_CACHE_DIRS):
        return f"public, max-age={LONG_MAX_AGE}"
    return "no-cache"


class CachedStatic(StaticFiles):
    """StaticFiles 에 캐시 헤더를 단다 (304 응답에도 같은 값)."""

    def file_response(self, full_path, stat_result, scope, status_code=200):
        response = super().file_response(full_path, stat_result, scope, status_code)
        path = scope.get("path", "")
        root = scope.get("root_path", "")
        sub = path[len(root):] if root and path.startswith(root) else path
        sub = sub.split("/static/", 1)[-1].lstrip("/")
        response.headers["Cache-Control"] = static_cache_control(sub, scope.get("query_string", b""))
        return response


COMPRESSIBLE = ("text/html", "text/css", "text/javascript", "application/javascript", "application/json",
                "application/manifest+json", "image/svg+xml")
MIN_SIZE = 1024  # 이보다 작은 응답은 줄여도 얻는 것이 없다
GZIP_LEVEL = 5  # 속도와 크기의 중간 (HTML 80KB 를 1ms 남짓에 1/6 로)


class GZipText:
    """글 종류 응답만 gzip 으로 보내는 ASGI 중간 처리기.

    응답 본문을 모아(이 앱은 흘려 보내는 응답이 없다) 다 받은 뒤 한 번에 줄인다. 압축하지 않는 경우:
    브라우저가 gzip 을 받지 않음, 이미 인코딩됨, 글 종류가 아님, 1KB 미만, 범위 요청(206), 본문 없는 응답(304·204·HEAD)."""

    def __init__(self, app, minimum_size: int = MIN_SIZE, level: int = GZIP_LEVEL) -> None:
        self.app = app
        self.minimum_size = minimum_size
        self.level = level

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        req = Headers(scope=scope)
        if "gzip" not in req.get("accept-encoding", "").lower() or "range" in req or scope.get("method") == "HEAD":
            await self.app(scope, receive, send)
            return

        start: dict | None = None
        chunks: list[bytes] = []
        passthrough = False

        async def wrapped(message) -> None:
            nonlocal start, passthrough
            if message["type"] == "http.response.start":
                headers = Headers(raw=message["headers"])
                ctype = headers.get("content-type", "").split(";", 1)[0].strip().lower()
                if (message["status"] not in (200, 201, 400, 403, 404, 409, 500, 503) or "content-encoding" in headers
                        or ctype not in COMPRESSIBLE):
                    passthrough = True
                    await send(message)
                    return
                start = message
                return
            if message["type"] != "http.response.body" or passthrough or start is None:
                await send(message)
                return
            chunks.append(message.get("body", b""))
            if message.get("more_body", False):
                return
            body = b"".join(chunks)
            headers = MutableHeaders(raw=start["headers"])
            if len(body) >= self.minimum_size:
                body = gzip.compress(body, compresslevel=self.level, mtime=0)
                headers["Content-Encoding"] = "gzip"
                headers.add_vary_header("Accept-Encoding")
                if "etag" in headers and not headers["etag"].startswith("W/"):
                    headers["ETag"] = "W/" + headers["etag"]  # 압축한 본문은 원본과 바이트가 다르다
            headers["Content-Length"] = str(len(body))
            await send(start)
            await send({"type": "http.response.body", "body": body, "more_body": False})

        await self.app(scope, receive, wrapped)

"""PC·휴대폰 "앱으로 설치" (PWA): 앱 설명 파일과 서비스 워커. 로그인 없이 연다.

브라우저는 앱 설명 파일을 쿠키 없이 받고, 로그인 화면에서도 설치할 수 있어야 하기 때문이다. 둘 다 비밀이 없다:
앱 이름(운영·베타 표시 포함)·아이콘·색과, 연결이 끊겼을 때 보일 화면 주소뿐이다.
서비스 워커는 주소 맨 위(/sw.js)에 있어야 모든 화면을 맡을 수 있으므로 /static 이 아니라 여기서 내려준다.
"""
from __future__ import annotations

import hashlib

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from pathlib import Path

router = APIRouter()

STATIC = Path(__file__).resolve().parent.parent / "static"
THEME_COLOR = "#ffffff"  # 창 제목 줄: 사이드 메뉴·위쪽 줄과 같은 흰 바탕 (app.css --surface)
BACKGROUND_COLOR = "#f3f5f9"  # 앱을 여는 동안의 바탕 (app.css --bg)


def app_name(label: str) -> str:
    return f"솔박스 {label}" if label else "솔박스"


def manifest(label: str = "") -> dict:
    name = app_name(label)
    return {
        "id": "/",
        "name": name,
        "short_name": name,
        "description": "솔루션 사업 워크스페이스",
        "lang": "ko",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "theme_color": THEME_COLOR,
        "background_color": BACKGROUND_COLOR,
        "icons": [
            {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/static/icons/maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }


def service_worker_text() -> str:
    """sw.js 의 캐시 이름에 연결 끊김 화면의 해시를 넣는다: 그 화면만 바뀌어도 워커 글이 달라져 기기가 새로 받는다."""
    offline = (STATIC / "offline.html").read_bytes()
    version = hashlib.sha1(offline).hexdigest()[:10]
    return (STATIC / "sw.js").read_text(encoding="utf-8").replace("__VERSION__", version)


@router.get("/manifest.webmanifest", include_in_schema=False)
def manifest_file(request: Request):
    label = request.app.state.templates.env.globals.get("instance_label") or ""
    return JSONResponse(manifest(label), media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})


@router.get("/sw.js", include_in_schema=False)
def service_worker():
    # no-cache: 업데이트 뒤 기기가 새 워커를 바로 확인하게 한다
    return Response(service_worker_text(), media_type="text/javascript; charset=utf-8", headers={"Cache-Control": "no-cache"})

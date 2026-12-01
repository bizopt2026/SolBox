"""제안서 아이콘 (제안서 스킬 3): Lucide(ISC 라이선스) 아이콘 중 제안서에 자주 나오는 개념을 골라 담은 목록.

그림은 `app/static/deck_icons/{white,slate}/<이름>.png`(128px, 흰색·슬레이트 두 벌)이고 라이선스 글은 `LICENSE-lucide.txt`.
개발용 `node scripts/render_deck_icons.js <lucide-static 의 icons 폴더>` 가 SVG 에서 만든다 (앱은 그리지 않는다).
AI 는 구성안 장의 `icons`(주 항목과 같은 순서)에 이 목록의 이름만 쓴다. 모르는 이름은 빈 값 (그릴 때 번호로 대신).
"""
from __future__ import annotations

from pathlib import Path

ICON_DIR = Path(__file__).parent / "static" / "deck_icons"
TONES = ("white", "slate")

ICONS: dict[str, str] = {
    # 문제·위험
    "triangle-alert": "경고·위험", "circle-alert": "주의·문제", "octagon-alert": "장애·중단", "bug": "결함·오류", "flame": "화재·과열",
    "trending-down": "감소·하락", "clock-alert": "지연", "hourglass": "시간 소요", "ban": "금지·불가", "unplug": "끊김",
    # 성과·효과
    "trending-up": "증가·성장", "chart-no-axes-combined": "성과 지표", "chart-column": "막대 그래프", "chart-pie": "비율", "gauge": "계측·성능",
    "target": "목표", "trophy": "성과·우수", "award": "인증·실적", "badge-check": "검증됨", "circle-check": "완료·충족",
    "piggy-bank": "비용 절감", "wallet": "예산·비용", "coins": "수익", "hand-coins": "투자", "receipt": "청구·정산", "percent": "비율·절감률",
    # 사람·조직
    "users": "사람·팀", "user-check": "담당자", "handshake": "협력·계약", "building-2": "기관·건물", "landmark": "공공기관", "briefcase": "사업",
    "graduation-cap": "교육", "headset": "고객 지원", "contact": "연락처", "messages-square": "소통·협의",
    # 일정·절차
    "calendar-check": "일정 확정", "calendar-clock": "일정", "clock": "시간", "timer": "기간·속도", "flag": "목표 지점·완료", "milestone": "단계·이정표",
    "route": "경로·계획", "list-checks": "점검 목록", "clipboard-check": "검수", "clipboard-list": "계획서", "file-text": "문서", "file-check": "승인 문서",
    "search-check": "진단·조사", "scan-search": "분석", "refresh-cw": "전환·교체", "repeat": "반복 운영", "rotate-ccw": "원복", "arrow-right-left": "이전·교환",
    "shuffle": "재배치", "git-branch": "분기·이중화", "git-merge": "통합", "workflow": "업무 흐름", "settings": "설정·운영", "wrench": "설치·정비",
    "hammer": "시공", "construction": "공사",
    # IT·통신
    "server": "서버·랙", "database": "데이터베이스", "hard-drive": "저장장치", "cpu": "AI·연산", "bot": "AI·자동화", "brain-circuit": "인공지능",
    "cloud": "클라우드", "network": "네트워크", "router": "라우터·스위치", "wifi": "무선망", "radio-tower": "기지국", "satellite-dish": "위성·수신",
    "antenna": "안테나", "cable": "케이블·회선", "plug": "전원 연결", "monitor": "관제 화면", "layout-dashboard": "대시보드", "app-window": "플랫폼·앱",
    "smartphone": "모바일", "code": "개발", "layers": "계층 구조", "boxes": "모듈", "package": "패키지·제품", "puzzle": "연동",
    "shield-check": "보안·안정", "lock": "보호·잠금", "key-round": "인증", "eye": "감시·가시성", "cctv": "CCTV", "scan-face": "얼굴 인식",
    "activity": "실시간 신호", "radar": "탐지", "signal": "신호 세기", "qr-code": "식별",
    # 에너지·설비·환경
    "zap": "전력·에너지", "battery-charging": "충전·ESS", "sun": "태양광", "wind": "바람·환기", "fan": "공조·냉방", "thermometer": "온도",
    "snowflake": "냉방", "droplets": "물·수처리", "waves": "물결·흐름", "leaf": "친환경", "recycle": "재활용·순환", "factory": "공장",
    "lightbulb": "조명·아이디어", "lamp-wall-up": "가로등·조명", "power": "전원",
    # 도시·교통·물류
    "truck": "물류·운송", "car": "차량", "train-front": "철도", "bus": "대중교통", "traffic-cone": "도로 공사", "map-pin": "위치·현장",
    "map": "지도·지역", "warehouse": "창고·물류센터", "container": "컨테이너", "house": "주거", "school": "학교", "hospital": "병원",
    "trees": "공원·녹지", "mountain": "산·지형", "anchor": "항만",
    # 일반
    "lightbulb-off": "낭비", "sparkles": "개선·혁신", "rocket": "빠른 시작", "check": "가능", "x": "불가", "plus": "추가", "search": "조회",
    "star": "핵심", "heart-handshake": "신뢰", "scale": "비교·균형", "globe": "전국·글로벌",
}
DEFAULT_ICON = ""


def icon_names() -> list[str]:
    return list(ICONS)


def clean_icon(value) -> str:
    """AI·폼이 준 아이콘 이름을 목록 값으로. 모르는 값·빈 값은 빈 문자열."""
    key = str(value or "").strip().lower()
    return key if key in ICONS else DEFAULT_ICON


def icon_path(name: str, tone: str = "white", icon_dir: Path | None = None) -> Path | None:
    if name not in ICONS or tone not in TONES:
        return None
    path = (ICON_DIR if icon_dir is None else icon_dir) / tone / f"{name}.png"
    return path if path.is_file() else None


def prompt_lines() -> str:
    """구성안 프롬프트에 넣는 아이콘 목록 (한 줄에 여러 개)."""
    items = [f"{k}({v})" for k, v in ICONS.items()]
    return "\n".join(", ".join(items[i:i + 8]) for i in range(0, len(items), 8))

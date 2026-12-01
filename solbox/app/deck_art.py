"""제안서 표지 그림 (제안서 스킬 2): 표지 오른쪽 면에 넣는 주제별 도면 그림 19종의 목록.

그림은 `app/static/deck_art/<id>.jpg`(표지 전체 16:9, 2400×1350)이고, 개발용 `node scripts/render_deck_art.js` 가
`scripts/deck_art/kv.html`(캔버스 그리기)로 만든다 (앱은 그리지 않고 파일만 읽는다). 화풍은 모두 같다(2026-12-02 개정): 짙은 남색 바탕 하나,
빛·입자·원근의 추상 형태(오른쪽), 왼쪽 글 자리의 짙은 그라데이션, 아래쪽 우상향 음영. 그림에 글자는 넣지 않는다.
AI 는 구성안을 만들 때 표지 장의 `cover_art` 로 하나를 고르고(`prompt_lines`), 모르는 값은 `DEFAULT_ART` 가 된다.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

ART_DIR = Path(__file__).parent / "static" / "deck_art"
DEFAULT_ART = "engineering"
ART_PX = (2400, 1350)  # JPEG 크기 (표지 전체 16:9)


@dataclass(frozen=True)
class Art:
    id: str
    name: str
    when: str


ARTS: tuple[Art, ...] = (
    Art("building-energy", "청사·건물 에너지 관리", "건물(청사·학교·병원·사옥)의 전력·에너지를 줄이는 제안, BEMS"),
    Art("hvac", "공조·냉난방 설비", "냉난방·공조·환기 설비를 바꾸거나 제어하는 제안"),
    Art("solar", "태양광 발전", "태양광 발전소·지붕 태양광·신재생 발전 제안"),
    Art("ess", "ESS·배터리", "에너지 저장 장치(ESS)·배터리·충방전 운영 제안"),
    Art("power-grid", "전력망·변전", "송배전·변전소·전력 설비·수배전 제안"),
    Art("metering-iot", "원격 검침·IoT", "원격 검침(AMI)·IoT 센서 망·현장 데이터 수집 제안"),
    Art("telecom-5g", "기지국·5G", "이동통신 기지국·5G·무선망·특화망 제안"),
    Art("fiber", "광통신망", "광케이블·유선 통신망·전송망 구축 제안"),
    Art("datacenter", "데이터센터", "데이터센터·서버실·전산 인프라 제안"),
    Art("ai-platform", "AI·데이터 분석 플랫폼", "AI 분석·데이터 플랫폼·소프트웨어 중심 제안"),
    Art("streetlight", "스마트 가로등·도시 조명", "가로등·보안등·도시 조명 원격 제어 제안"),
    Art("smart-city", "스마트시티 통합 플랫폼", "도시 전체 서비스를 묶는 스마트시티·통합 플랫폼 제안"),
    Art("cctv-control", "CCTV·통합 관제", "CCTV·영상 관제·통합 관제 센터 제안"),
    Art("road-its", "도로·교통(ITS)", "도로 교통 신호·지능형 교통 체계(ITS)·주차 제안"),
    Art("railway", "철도", "철도 신호·통신·전철 전력·역사 설비 제안"),
    Art("safety-disaster", "안전·재난 감지", "시설물 안전 감시·재난 감지·조기 경보 제안"),
    Art("smart-factory", "스마트팩토리·생산 설비", "공장 생산 설비·스마트팩토리·설비 예지 보전 제안"),
    Art("water", "상하수도·수처리", "상수도·하수도·정수·수처리 설비 제안"),
    Art("engineering", "엔지니어링·시스템 통합 (기본)", "NW·NI·데이터센터·MEP·SI·플랫폼을 함께 다루는 통합 제안, 또는 위의 어느 주제에도 딱 맞지 않을 때"),
)
_BY_ID = {a.id: a for a in ARTS}


def art_ids() -> list[str]:
    return [a.id for a in ARTS]


def clean_art(value) -> str:
    """AI·폼이 준 그림 id 를 목록 값으로. 모르는 값·빈 값은 `DEFAULT_ART`."""
    key = str(value or "").strip().lower()
    return key if key in _BY_ID else DEFAULT_ART


def art_name(art_id: str) -> str:
    return _BY_ID[clean_art(art_id)].name


def art_path(art_id: str, art_dir: Path | None = None) -> Path | None:
    """그림 파일 경로 (목록에 없거나 파일이 없으면 None)."""
    if art_id not in _BY_ID:
        return None
    path = (ART_DIR if art_dir is None else art_dir) / f"{art_id}.jpg"
    return path if path.is_file() else None


def prompt_lines() -> str:
    """구성안 프롬프트에 넣는 그림 목록."""
    return "\n".join(f"- {a.id}: {a.name} (언제: {a.when})" for a in ARTS)

#!/usr/bin/env python3
"""국내 여행지 추천 프로그램.

여행 날짜를 입력받아 아래 순서로 여러 API를 엮어 최종 리포트를 만든다.

    [1/3] Gemini API (POST)  : 날짜 -> 추천 지역 JSON
    [2/3] Kakao Local (GET)  : 추천 지역 -> 맛집 목록
    [3/3] Gemini API (POST)  : 위 두 결과 -> 최종 여행 리포트(Markdown)

실행 예시:
    python travel_planner.py --date "2026-03-15"
    python travel_planner.py --date "2026-03-15" --cities 3
    python travel_planner.py --date "2026-03-15" --refresh
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

# --------------------------------------------------------------------------
# 상수
# --------------------------------------------------------------------------

GEMINI_MODEL = "gemini-3.5-flash"
GEMINI_ENDPOINT = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    f"{GEMINI_MODEL}:generateContent"
)

KAKAO_KEYWORD_ENDPOINT = "https://dapi.kakao.com/v2/local/search/keyword.json"
KAKAO_CATEGORY_FOOD = "FD6"  # 음식점 카테고리 그룹 코드

RESULTS_DIR = Path("results")
REQUEST_TIMEOUT = 30  # 초
REQUEST_TIMEOUT = 120  # 초

REQUIRED_ENV_KEYS = ("GEMINI_API_KEY", "KAKAO_REST_API_KEY")

# 1차 추천 응답 스키마. Gemini가 이 구조를 벗어나지 않도록 강제한다.
RECOMMEND_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "recommended_cities": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "city": {"type": "string"},
                    "weather": {"type": "string"},
                    "events": {"type": "array", "items": {"type": "string"}},
                    "reason": {"type": "string"},
                },
                "required": ["city", "weather", "events", "reason"],
            },
        }
    },
    "required": ["recommended_cities"],
}


# --------------------------------------------------------------------------
# 오류 수집
# --------------------------------------------------------------------------


class ErrorCollector:
    """실행 중 발생한 오류를 모아 두었다가 결과물에 함께 저장한다.

    API 하나가 실패해도 프로그램을 멈추지 않고, 어디서 무엇이 잘못됐는지만
    기록한 뒤 다음 단계로 넘어가기 위한 장치다.
    """

    def __init__(self) -> None:
        self._items: list[dict[str, str]] = []

    def add(self, step: str, error_type: str, message: str) -> None:
        self._items.append(
            {"step": step, "type": error_type, "message": str(message)[:500]}
        )

    def to_list(self) -> list[dict[str, str]]:
        return list(self._items)

    def __len__(self) -> int:
        return len(self._items)


# --------------------------------------------------------------------------
# 설정 / 보안
# --------------------------------------------------------------------------


def mask_secret(value: str, keep: int = 4) -> str:
    """로그나 오류 메시지에 키가 그대로 찍히지 않도록 가린다."""
    if not value:
        return "(미설정)"
    if len(value) <= keep:
        return "*" * len(value)
    return value[:keep] + "*" * (len(value) - keep)


def print_key_setup_guide() -> None:
    print(
        "\n[설정 방법]\n"
        "  1) 프로젝트 루트에 .env 파일을 만듭니다 (.env.example 참고).\n"
        "  2) 아래 두 줄을 채워 넣습니다.\n"
        "\n"
        "       GEMINI_API_KEY=발급받은_키\n"
        "       KAKAO_REST_API_KEY=발급받은_키\n"
        "\n"
        "  또는 환경변수로 직접 설정할 수도 있습니다.\n"
        "     Windows PowerShell : $env:GEMINI_API_KEY=\"YOUR_KEY\"\n"
        "     macOS / Linux      : export GEMINI_API_KEY=\"YOUR_KEY\"\n"
        "\n"
        "  키 발급처\n"
        "     Gemini : https://aistudio.google.com/apikey\n"
        "     Kakao  : https://developers.kakao.com  ->  내 애플리케이션\n"
        "              [카카오맵] > 사용 설정을 ON으로 바꾼 뒤\n"
        "              [앱 키] 탭의 'REST API 키'를 사용합니다.\n",
        file=sys.stderr,
    )


def load_config() -> dict[str, str]:
    """.env 또는 환경변수에서 API 키를 읽는다. 없으면 즉시 종료한다."""
    load_dotenv()

    config = {name: os.getenv(name, "").strip() for name in REQUIRED_ENV_KEYS}
    missing = [name for name, value in config.items() if not value]

    if missing:
        print(
            f"[오류] API 키가 설정되지 않았습니다: {', '.join(missing)}",
            file=sys.stderr,
        )
        print_key_setup_guide()
        sys.exit(1)

    return config


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def valid_date(value: str) -> str:
    """YYYY-MM-DD 형식인지 검증한다. 아니면 argparse가 사용법을 출력하고 종료한다."""
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"날짜 형식이 올바르지 않습니다: {value!r} (예: 2026-03-15)"
        )
    return value


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="travel_planner.py",
        description="LLM API와 지도 API를 엮어 국내 여행 리포트를 생성합니다.",
    )
    parser.add_argument(
        "--date",
        required=True,
        type=valid_date,
        metavar="YYYY-MM-DD",
        help="여행 날짜 (필수)",
    )
    parser.add_argument(
        "--cities",
        type=int,
        choices=[1, 2, 3],
        default=1,
        help="추천받을 지역 수 (기본 1, 최대 3)",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="저장된 결과가 있어도 무시하고 API를 다시 호출합니다.",
    )
    return parser.parse_args(argv)


# --------------------------------------------------------------------------
# Gemini API (POST)
# --------------------------------------------------------------------------


def strip_code_fence(text: str) -> str:
    """```json ... ``` 로 감싸져 온 응답에서 본문만 꺼낸다."""
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped

    lines = stripped.splitlines()
    if lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


def gemini_generate(
    api_key: str,
    prompt: str,
    *,
    response_schema: dict[str, Any] | None = None,
    temperature: float = 0.7,
) -> str:
    """Gemini에 POST 요청을 보내고 응답 텍스트를 돌려준다.

    Kakao Local이 URL 쿼리로 조건을 넘기는 GET인 것과 달리,
    Gemini는 프롬프트와 생성 옵션을 JSON 본문에 담아 보내는 POST다.
    """
    payload: dict[str, Any] = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperature},
    }

    # 스키마를 넘기면 응답이 반드시 JSON 형태로 오도록 강제된다.
    if response_schema is not None:
        payload["generationConfig"]["responseMimeType"] = "application/json"
        payload["generationConfig"]["responseSchema"] = response_schema

    response = requests.post(
        GEMINI_ENDPOINT,
        headers={
            "x-goog-api-key": api_key,  # 키는 URL이 아니라 헤더로 보낸다
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()

    data = response.json()
    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError("Gemini 응답에 candidates가 없습니다.")

    parts = candidates[0].get("content", {}).get("parts") or []
    text = "".join(part.get("text", "") for part in parts).strip()
    if not text:
        finish = candidates[0].get("finishReason", "UNKNOWN")
        raise RuntimeError(f"Gemini 응답 본문이 비어 있습니다. (finishReason={finish})")

    return text


def build_recommend_prompt(date: str, count: int) -> str:
    return f"""당신은 국내 여행 플래너입니다.

여행 날짜: {date}
이 시기에 여행하기 좋은 국내 여행지 {count}곳을 추천하세요.

각 지역마다 아래 항목을 작성합니다.
- city: 지역 이름. 지도 API의 장소 검색어로 그대로 쓰이므로
        "제주", "강릉", "여수"처럼 짧은 도시/지역 단위 명칭으로 작성합니다.
- weather: 해당 시기의 일반적인 날씨 요약 (1~2문장)
- events: 그 시기에 열릴 만한 행사나 축제 후보 1~3개
- reason: 추천 근거 2~4문장

JSON만 출력합니다. 설명 문장이나 코드블록 표시는 넣지 않습니다."""


def build_retry_prompt(date: str, count: int) -> str:
    return f"""직전 응답을 JSON으로 파싱하지 못했습니다.
아래 구조의 JSON만 정확히 다시 출력하세요. 코드블록과 설명 문장은 금지합니다.

{{"recommended_cities": [{{"city": "", "weather": "", "events": [""], "reason": ""}}]}}

여행 날짜: {date}
지역 개수: {count}"""


def parse_recommendation(raw_text: str) -> list[dict[str, Any]]:
    """응답 문자열을 파싱하고 필수 키가 모두 있는지 확인한다."""
    parsed = json.loads(strip_code_fence(raw_text))

    cities = parsed.get("recommended_cities")
    if not isinstance(cities, list) or not cities:
        raise ValueError("recommended_cities가 비어 있거나 배열이 아닙니다.")

    normalized: list[dict[str, Any]] = []
    for item in cities:
        if not isinstance(item, dict):
            raise ValueError("recommended_cities 항목이 객체가 아닙니다.")

        city = str(item.get("city", "")).strip()
        if not city:
            raise ValueError("city 값이 비어 있습니다.")

        events = item.get("events", [])
        if not isinstance(events, list):
            events = [str(events)]

        normalized.append(
            {
                "city": city,
                "weather": str(item.get("weather", "")).strip(),
                "events": [str(e).strip() for e in events if str(e).strip()],
                "reason": str(item.get("reason", "")).strip(),
            }
        )

    return normalized


def recommend_cities(
    api_key: str, date: str, count: int, errors: ErrorCollector
) -> list[dict[str, Any]]:
    """[1/3] 추천 지역 JSON을 받아온다. 파싱 실패 시 재시도는 최대 1회."""
    attempts = [
        ("first", build_recommend_prompt(date, count), RECOMMEND_SCHEMA),
        ("retry", build_retry_prompt(date, count), None),
    ]

    for label, prompt, schema in attempts:
        try:
            raw = gemini_generate(
                api_key, prompt, response_schema=schema, temperature=0.7
            )
            cities = parse_recommendation(raw)
            if label == "retry":
                print("    - 재시도 성공")
            return cities[:count]

        except requests.exceptions.RequestException as exc:
            # 네트워크/인증 오류는 재시도해도 같은 결과이므로 즉시 중단한다.
            errors.add("llm_recommend", classify_http_error(exc), str(exc))
            return []

        except (json.JSONDecodeError, ValueError, RuntimeError) as exc:
            errors.add("llm_recommend", "PARSE_ERROR", f"[{label}] {exc}")
            if label == "first":
                print(f"    - JSON 파싱 실패: {exc}")
                print("    - 필수 키만 다시 요청합니다 (재시도 1회)")

    return []


# --------------------------------------------------------------------------
# Kakao Local API (GET)
# --------------------------------------------------------------------------


def classify_http_error(exc: Exception) -> str:
    """예외 종류를 errors 섹션에 기록할 타입 문자열로 바꾼다."""
    if isinstance(exc, requests.exceptions.Timeout):
        return "NETWORK_ERROR"
    if isinstance(exc, requests.exceptions.ConnectionError):
        return "NETWORK_ERROR"
    if isinstance(exc, requests.exceptions.HTTPError) and exc.response is not None:
        status = exc.response.status_code
        if status in (401, 403):
            return "AUTH_ERROR"
        if status == 429:
            return "QUOTA_ERROR"
        return "HTTP_ERROR"
    return "NETWORK_ERROR"


def normalize_place(document: dict[str, Any]) -> dict[str, Any]:
    """Kakao 응답 항목을 과제에서 요구하는 필드 이름으로 정리한다."""

    def to_float(value: Any) -> float | None:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    return {
        "name": document.get("place_name", ""),
        "address": document.get("road_address_name")
        or document.get("address_name", ""),
        "category": document.get("category_name", ""),
        "url": document.get("place_url", ""),
        "phone": document.get("phone", ""),
        "x": to_float(document.get("x")),  # 경도(lng)
        "y": to_float(document.get("y")),  # 위도(lat)
    }


def search_restaurants(
    api_key: str, city: str, errors: ErrorCollector
) -> list[dict[str, Any]]:
    """[2/3] 도시 이름으로 맛집을 검색한다. 실패해도 예외를 밖으로 던지지 않는다."""
    query = f"{city} 맛집"

    try:
        response = requests.get(
            KAKAO_KEYWORD_ENDPOINT,
            headers={"Authorization": f"KakaoAK {api_key}"},
            params={
                "query": query,
                "category_group_code": KAKAO_CATEGORY_FOOD,
                "size": RESTAURANTS_PER_CITY,
                "sort": "accuracy",
            },
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        documents = response.json().get("documents", [])

    except requests.exceptions.RequestException as exc:
        error_type = classify_http_error(exc)
        errors.add("place_search", error_type, f"query={query} / {exc}")

        if error_type == "AUTH_ERROR":
            print("    - 오류: 인증 실패. KAKAO_REST_API_KEY와 카카오맵 사용 설정을 확인하세요.")
        elif error_type == "QUOTA_ERROR":
            print("    - 오류: 호출 한도 초과(429).")
        else:
            print(f"    - 오류: {error_type}")
        print("    - 맛집 섹션은 '데이터 없음'으로 처리하고 계속 진행합니다.")
        return []

    except ValueError as exc:  # 응답이 JSON이 아닌 경우
        errors.add("place_search", "PARSE_ERROR", f"query={query} / {exc}")
        print("    - 오류: 응답을 JSON으로 읽지 못했습니다.")
        return []

    if not documents:
        errors.add("place_search", "EMPTY_RESULT", f"0 results for query={query}")
        print(f"    - {city}: 검색 결과 0건 (다음 단계로 진행)")
        return []

    places = [normalize_place(doc) for doc in documents]
    print(f"    - {city}: 맛집 {len(places)}곳 검색 완료")
    return places


# --------------------------------------------------------------------------
# 리포트 생성
# --------------------------------------------------------------------------


def build_report_prompt(
    date: str, cities: list[dict[str, Any]], restaurants: dict[str, list[dict]]
) -> str:
    data = json.dumps(
        {"date": date, "recommended_cities": cities, "restaurants": restaurants},
        ensure_ascii=False,
        indent=2,
    )

    return f"""아래 데이터를 바탕으로 국내 여행 추천 리포트를 한국어 마크다운으로 작성하세요.

[데이터]
{data}

[작성 규칙]
- 아래 헤딩 구조를 그대로 사용합니다.

  # {date} 국내 여행 추천 리포트
  ## 추천 지역
  ## 추천 이유
  ## 날씨 요약
  ## 행사/축제
  ## 맛집 추천
  ## 1일 일정 제안

- 지역이 2곳 이상이면 각 섹션 안에서 지역별로 ### 소제목을 나눠 정리합니다.
- 맛집은 데이터에 있는 가게만 사용합니다. 새로운 가게 이름을 지어내지 않습니다.
- 어떤 지역의 맛집 목록이 비어 있으면, 그 지역의 맛집 항목에는
  "데이터 없음"이라고만 적습니다.
- 1일 일정은 오전 / 오후 / 저녁 세 구간으로 작성합니다.
  맛집 데이터가 있으면 실제 가게 이름을 식사 시간대에 배치하고,
  없으면 가게 이름 없이 활동 위주로 작성합니다.
- 마크다운 본문만 출력합니다. 전체를 코드블록으로 감싸지 않습니다."""


def build_fallback_report(
    date: str, cities: list[dict[str, Any]], restaurants: dict[str, list[dict]]
) -> str:
    """리포트 생성 API가 실패했을 때 수집된 데이터만으로 조립하는 최소 리포트."""
    lines = [f"# {date} 국내 여행 추천 리포트", ""]
    lines.append("> 리포트 생성 API 호출에 실패하여, 수집된 데이터로만 구성한 리포트입니다.")
    lines.append("")

    lines.append("## 추천 지역")
    for city in cities:
        lines.append(f"- {city['city']}")
    lines.append("")

    lines.append("## 추천 이유")
    for city in cities:
        lines.append(f"### {city['city']}")
        lines.append(city["reason"] or "내용 없음")
        lines.append("")

    lines.append("## 날씨 요약")
    for city in cities:
        lines.append(f"- **{city['city']}**: {city['weather'] or '내용 없음'}")
    lines.append("")

    lines.append("## 행사/축제")
    for city in cities:
        lines.append(f"### {city['city']}")
        if city["events"]:
            lines.extend(f"- {event}" for event in city["events"])
        else:
            lines.append("- 데이터 없음")
        lines.append("")

    lines.append("## 맛집 추천")
    for city in cities:
        name = city["city"]
        lines.append(f"### {name}")
        places = restaurants.get(name, [])
        if places:
            for place in places:
                parts = [f"**{place['name']}**"]
                if place["address"]:
                    parts.append(place["address"])
                if place["category"]:
                    parts.append(place["category"])
                line = f"- {' / '.join(parts)}"
                if place["url"]:
                    line += f" ([지도]({place['url']}))"
                lines.append(line)
        else:
            lines.append("- 데이터 없음")
        lines.append("")

    lines.append("## 1일 일정 제안")
    lines.append("- 리포트 생성 실패로 일정 제안을 만들지 못했습니다.")
    lines.append("")

    return "\n".join(lines)


def append_errors_section(report: str, errors: list[dict[str, str]]) -> str:
    """오류 요약은 LLM에 맡기지 않고 실제 기록으로 직접 붙인다."""
    lines = [report.rstrip(), "", "## 오류 요약(errors)", ""]

    if not errors:
        lines.append("- 발생한 오류 없음")
    else:
        for item in errors:
            lines.append(f"- `{item['step']}` / `{item['type']}` — {item['message']}")

    lines.append("")
    return "\n".join(lines)


def generate_report(
    api_key: str,
    date: str,
    cities: list[dict[str, Any]],
    restaurants: dict[str, list[dict]],
    errors: ErrorCollector,
) -> str:
    """[3/3] 최종 리포트를 만든다. 실패하면 로컬 폴백으로 대체한다."""
    try:
        prompt = build_report_prompt(date, cities, restaurants)
        report = gemini_generate(api_key, prompt, temperature=0.8)
        return strip_code_fence(report)

    except (requests.exceptions.RequestException, RuntimeError, ValueError) as exc:
        error_type = (
            classify_http_error(exc)
            if isinstance(exc, requests.exceptions.RequestException)
            else "LLM_ERROR"
        )
        errors.add("llm_report", error_type, str(exc))
        print(f"    - 오류: 리포트 생성 실패 ({error_type})")
        print("    - 수집된 데이터로 최소 리포트를 대신 생성합니다.")
        return build_fallback_report(date, cities, restaurants)


# --------------------------------------------------------------------------
# 저장 / 캐시
# --------------------------------------------------------------------------


def raw_path(date: str) -> Path:
    return RESULTS_DIR / f"{date}_raw.json"


def report_path(date: str) -> Path:
    return RESULTS_DIR / f"{date}_travel_plan.md"


def load_cache(date: str, needed_cities: int) -> dict[str, Any] | None:
    """같은 날짜의 원본 JSON이 있고 지역 수가 충분하면 재사용한다."""
    path = raw_path(date)
    if not path.exists():
        return None

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None

    cities = data.get("recommended_cities")
    if not isinstance(cities, list) or len(cities) < needed_cities:
        return None

    return data


def build_raw_payload(
    date: str,
    cities: list[dict[str, Any]],
    restaurants: dict[str, list[dict]],
    errors: list[dict[str, str]],
) -> dict[str, Any]:
    """원본 데이터 JSON을 만든다.

    과제 필수 스키마(recommended_city / weather / events / reason)를 최상위에 두고,
    보너스인 복수 지역 정보는 recommended_cities 배열로 함께 담는다.
    """
    payload: dict[str, Any] = {
        "date": date,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }

    if cities:
        first = cities[0]
        payload.update(
            {
                "recommended_city": first["city"],
                "weather": first["weather"],
                "events": first["events"],
                "reason": first["reason"],
            }
        )

    payload["recommended_cities"] = cities
    payload["restaurants"] = restaurants
    payload["errors"] = errors
    return payload


def save_results(date: str, payload: dict[str, Any], report: str) -> tuple[Path, Path]:
    RESULTS_DIR.mkdir(exist_ok=True)

    json_path = raw_path(date)
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    md_path = report_path(date)
    md_path.write_text(report, encoding="utf-8")

    return json_path, md_path


# --------------------------------------------------------------------------
# 메인 흐름
# --------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config = load_config()
    errors = ErrorCollector()

    print(f"\n여행 날짜: {args.date} / 추천 지역 수: {args.cities}")
    print(f"Kakao 키: {mask_secret(config['KAKAO_REST_API_KEY'])}\n")

    cache = None if args.refresh else load_cache(args.date, args.cities)

    if cache is not None:
        # ---- 캐시 경로: LLM 1차 호출과 지도 API 호출을 건너뛴다 ----
        cities = cache["recommended_cities"][: args.cities]
        restaurants = {
            city["city"]: cache.get("restaurants", {}).get(city["city"], [])
            for city in cities
        }
        print(f"[1/3] 캐시 사용 ({raw_path(args.date)}) — API 호출을 건너뜁니다.")
        print(f"    - recommended_city: \"{cities[0]['city']}\"")
        print("[2/3] 맛집 검색 건너뜀 (캐시된 결과 사용)")
        for name, places in restaurants.items():
            state = f"{len(places)}곳" if places else "데이터 없음"
            print(f"    - {name}: {state}")

    else:
        # ---- [1/3] 추천 지역 ----
        print("[1/3] 1차 추천 생성 중(LLM)...")
        cities = recommend_cities(
            config["GEMINI_API_KEY"], args.date, args.cities, errors
        )

        if not cities:
            print("\n[중단] 추천 지역을 받지 못해 리포트를 생성할 수 없습니다.")
            RESULTS_DIR.mkdir(exist_ok=True)
            payload = build_raw_payload(args.date, [], {}, errors.to_list())
            raw_path(args.date).write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(f"오류 내역은 {raw_path(args.date)} 에 저장했습니다.")
            return 1

        for city in cities:
            print(f"    - recommended_city: \"{city['city']}\"")

        # ---- [2/3] 맛집 검색 ----
        print("[2/3] 맛집 검색 중(지도/장소 API)...")
        restaurants = {
            city["city"]: search_restaurants(
                config["KAKAO_REST_API_KEY"], city["city"], errors
            )
            for city in cities
        }

    # ---- [3/3] 리포트 ----
    print("[3/3] 최종 리포트 생성 중(LLM)...")
    report = generate_report(
        config["GEMINI_API_KEY"], args.date, cities, restaurants, errors
    )
    report = append_errors_section(report, errors.to_list())
    print("    - 리포트 생성 완료")

    payload = build_raw_payload(args.date, cities, restaurants, errors.to_list())
    json_path, md_path = save_results(args.date, payload, report)

    print(f"\n완료! {md_path} 를 확인하세요.")
    print(f"원본 데이터: {json_path}")
    if len(errors):
        print(f"기록된 오류 {len(errors)}건 — 리포트의 '오류 요약' 섹션을 확인하세요.")

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n중단되었습니다.", file=sys.stderr)
        sys.exit(130)

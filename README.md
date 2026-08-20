# 국내 여행지 추천 프로그램

여행 날짜를 입력하면 **LLM API**가 그 시기에 가기 좋은 국내 여행지를 추천하고,
**지도 API**가 해당 지역의 맛집을 검색한 뒤, 두 결과를 합쳐
**최종 여행 리포트(Markdown)** 를 생성하는 CLI 프로그램입니다.

단일 API 호출이 아니라, 앞 단계의 출력이 다음 단계의 입력이 되는 형태로
세 번의 API 호출을 엮은 것이 이 프로그램의 핵심입니다.

## 동작 흐름

```
  --date "2026-03-15"
        │
        ▼  ① Gemini API  (HTTP POST)
   추천 지역 JSON  { recommended_city, weather, events[], reason }
        │
        ▼  ② Kakao Local API  (HTTP GET)
   맛집 목록  [{ name, address, category, url, x, y }, ...]
        │
        ▼  ③ Gemini API  (HTTP POST)
   최종 여행 리포트 (Markdown)
        │
        ▼
   results/2026-03-15_raw.json      ← 원본 데이터 + 오류 요약
   results/2026-03-15_travel_plan.md ← 최종 리포트
```

두 API의 HTTP 메서드가 다릅니다. Kakao Local은 검색 조건을 URL 쿼리스트링에
실어 보내는 **GET**이고, Gemini는 프롬프트와 생성 옵션을 JSON 본문에 담아
보내는 **POST**입니다. 두 방식을 같은 `requests` 라이브러리로 나란히
호출하도록 작성했습니다.

## 사용 기술

| 구분 | 선택 |
|---|---|
| LLM API | Google Gemini (`gemini-3.5-flash`) |
| 지도/장소 API | Kakao Local — 키워드로 장소 검색 |
| 언어 | Python 3.10 이상 |
| 라이브러리 | `requests`, `python-dotenv` |

## 설치

```bash
git clone <이 저장소 주소>
cd travel-planner

python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

## API 키 발급

### 1. Gemini API 키

1. https://aistudio.google.com/apikey 접속
2. **Create API key** 클릭 후 발급된 키 복사

### 2. Kakao REST API 키

1. https://developers.kakao.com 접속 후 애플리케이션 추가
2. **[내 애플리케이션] > [카카오맵] > 사용 설정**을 **ON**으로 변경
   (2026년 7월 21일부터 이 설정을 켜지 않으면 로컬 API가 401/403을 반환합니다)
3. **[앱 키]** 탭의 **REST API 키** 복사
   - JavaScript 키가 아니라 **REST API 키**입니다

## API 키 설정

`.env.example`을 복사해 `.env`를 만들고 값을 채웁니다.

```bash
cp .env.example .env      # Windows: copy .env.example .env
```

```
GEMINI_API_KEY=발급받은_키
KAKAO_REST_API_KEY=발급받은_키
```

`.env` 파일 대신 환경변수로 설정할 수도 있습니다.

```powershell
# Windows PowerShell (현재 세션에만 적용)
$env:GEMINI_API_KEY="YOUR_KEY"
$env:KAKAO_REST_API_KEY="YOUR_KEY"
```

```bash
# macOS / Linux (현재 세션에만 적용)
export GEMINI_API_KEY="YOUR_KEY"
export KAKAO_REST_API_KEY="YOUR_KEY"
```

키가 하나라도 설정되어 있지 않으면 프로그램은 API를 호출하지 않고
설정 방법을 안내한 뒤 즉시 종료합니다.

## 실행

```bash
python travel_planner.py --date "2026-03-15"
```

### 옵션

| 옵션 | 필수 | 기본값 | 설명 |
|---|:---:|---|---|
| `--date` | ✅ | — | 여행 날짜. `YYYY-MM-DD` 형식 |
| `--cities` | | `1` | 추천받을 지역 수 (1~3) |
| `--refresh` | | 꺼짐 | 저장된 결과를 무시하고 API를 다시 호출 |

날짜 형식이 잘못되면 사용법을 출력하고 종료합니다.

```bash
$ python travel_planner.py --date "2026-13-99"
usage: travel_planner.py [-h] --date YYYY-MM-DD [--cities {1,2,3}] [--refresh]
travel_planner.py: error: argument --date: 날짜 형식이 올바르지 않습니다: '2026-13-99' (예: 2026-03-15)
```

### 실행 예시

```
$ python travel_planner.py --date "2026-03-15"

여행 날짜: 2026-03-15 / 추천 지역 수: 1
Kakao 키: a1b2************************

[1/3] 1차 추천 생성 중(LLM)...
    - recommended_city: "제주"
[2/3] 맛집 검색 중(지도/장소 API)...
    - 제주: 맛집 5곳 검색 완료
[3/3] 최종 리포트 생성 중(LLM)...
    - 리포트 생성 완료

완료! results/2026-03-15_travel_plan.md 를 확인하세요.
원본 데이터: results/2026-03-15_raw.json
```

## 결과물 확인

실행이 끝나면 `results/` 폴더에 두 개의 파일이 생성됩니다.

### `results/{날짜}_raw.json` — 원본 데이터

```json
{
  "date": "2026-03-15",
  "recommended_city": "제주",
  "weather": "3월 중순 평균 15°C 내외, 바람이 있으나 비교적 온화함",
  "events": ["유채꽃 축제"],
  "reason": "3월 중순은 제주가 봄꽃을 즐기기 좋은 시기입니다. ...",
  "recommended_cities": [ { "city": "제주", "weather": "...", "events": [], "reason": "..." } ],
  "restaurants": {
    "제주": [
      {
        "name": "...", "address": "...", "category": "음식점 > 한식",
        "url": "http://place.map.kakao.com/...", "x": 126.5, "y": 33.5
      }
    ]
  },
  "errors": []
}
```

최상위의 `recommended_city` / `weather` / `events` / `reason`은 단일 지역
기준 필수 스키마이고, `recommended_cities` 배열은 복수 지역 추천(보너스)
결과입니다. 지역이 하나일 때는 두 값이 같은 내용을 가리킵니다.

### `results/{날짜}_travel_plan.md` — 최종 리포트

```
# 2026-03-15 국내 여행 추천 리포트
## 추천 지역
## 추천 이유
## 날씨 요약
## 행사/축제
## 맛집 추천
## 1일 일정 제안
## 오류 요약(errors)
```

`오류 요약` 섹션은 LLM이 작성하지 않고, 실행 중 실제로 기록된 오류 목록을
프로그램이 직접 붙입니다. 리포트에 없는 오류가 지어내지는 일을 막기 위한
처리입니다.

## 오류 처리 정책

외부 API는 언제든 실패할 수 있으므로, 어떤 단계가 실패해도 가능한 한
리포트까지는 도달하도록 설계했습니다.

| 상황 | 프로그램 동작 | `errors[].type` | 리포트 |
|---|---|---|---|
| API 키 미설정 | 즉시 종료 + 설정 방법 안내 | — | 생성하지 않음 |
| 지도 API 인증 실패 (401/403) | 계속 진행 | `AUTH_ERROR` | 맛집 = 데이터 없음 |
| 지도 API 검색 결과 0건 | 계속 진행 | `EMPTY_RESULT` | 맛집 = 데이터 없음 |
| 지도 API 호출 한도 초과 (429) | 계속 진행 | `QUOTA_ERROR` | 맛집 = 데이터 없음 |
| 네트워크 오류 / 타임아웃 | 계속 진행 | `NETWORK_ERROR` | 맛집 = 데이터 없음 |
| LLM JSON 파싱 실패 | **재시도 1회** 후 실패 시 종료 | `PARSE_ERROR` | 생성하지 않음 |
| 리포트 생성 API 실패 | 수집 데이터로 최소 리포트 조립 | `LLM_ERROR` | 폴백 리포트 생성 |

JSON 파싱 실패 시 재시도는 **최대 1회**입니다. 두 번째 요청에서는 필수 키만
담긴 최소 구조를 다시 출력하도록 프롬프트를 바꿔 보냅니다.

### 개발 중 실제로 발생한 오류

| 오류 | 원인 | 대응 |
|---|---|---|
| `404 Not Found` | `gemini-2.5-flash` 서비스 종료 | 모델명을 `GEMINI_MODEL` 상수로 분리해 둔 덕에 한 줄 수정으로 대응 |
| `503 Service Unavailable` | Gemini 서버 일시 과부하 | 폴백 리포트로 결과물을 남기고 계속 진행 |
| `Read timed out` | 지역 3곳 리포트 생성이 30초 초과 | `REQUEST_TIMEOUT`을 120초로 상향 |

세 경우 모두 프로그램이 중단되지 않고 결과 파일을 남겼습니다.
인증(401)이나 쿼터(429)만이 아니라, 공급자 측 모델 수명주기 변경이나
입력량 증가에 따른 타임아웃도 외부 API 연동에서 실제로 마주치는 오류입니다.

## 보너스 기능

### 복수 지역 추천

```bash
python travel_planner.py --date "2026-03-15" --cities 3
```

세 지역을 추천받고 각각에 대해 맛집을 검색합니다. 리포트에서는 섹션마다
지역별 소제목으로 나뉘어 정리됩니다. 지도 API 호출은 지역 수만큼 반복되지만
LLM 호출 횟수는 그대로 2회입니다.

### 결과 캐싱

같은 `--date`로 다시 실행하면 이미 저장된 `results/{날짜}_raw.json`을 재사용해
**1단계(LLM 추천)와 2단계(맛집 검색)를 건너뜁니다.** 리포트만 다시 생성하므로
API 호출이 3회에서 1회로 줄어듭니다.

```
[1/3] 캐시 사용 (results/2026-03-15_raw.json) — API 호출을 건너뜁니다.
[2/3] 맛집 검색 건너뜀 (캐시된 결과 사용)
[3/3] 최종 리포트 생성 중(LLM)...
```

저장된 지역 수가 요청한 `--cities`보다 적으면 캐시를 무시하고 다시 호출합니다.
캐시를 강제로 무시하려면 `--refresh`를 붙입니다.

## 보안 주의 사항

- **API 키를 코드에 직접 작성하지 않습니다.** 모든 키는 `.env` 또는 환경변수에서 읽습니다.
- `.env`는 `.gitignore`에 등록되어 있습니다. **저장소를 만들 때 `.gitignore`를 먼저 커밋하세요.** 공개 저장소에 키가 한 번이라도 커밋되면 이후 파일을 삭제해도 Git 히스토리에 남으며, 그 시점에서 유효한 대응은 키 재발급뿐입니다.
- 실제 키 값은 `.env.example`, `README.md`, `results/` 어디에도 넣지 않습니다.
- 두 API 모두 키를 URL 쿼리스트링이 아닌 **요청 헤더**로 전송합니다. 키가 로그나 브라우저 기록에 남지 않게 하기 위해서입니다.
  - Kakao: `Authorization: KakaoAK {REST_API_KEY}`
  - Gemini: `x-goog-api-key: {API_KEY}`
- 실행 로그에 출력되는 키는 앞 4자리만 남기고 마스킹됩니다.

## 프로젝트 구조

```
travel-planner/
├── travel_planner.py    # 메인 프로그램
├── requirements.txt
├── .env.example         # 키 이름만 담긴 템플릿 (커밋 O)
├── .env                 # 실제 키 (커밋 X, .gitignore 처리)
├── .gitignore
├── README.md
└── results/             # 실행 결과 (커밋 O)
    ├── 2026-03-15_raw.json
    └── 2026-03-15_travel_plan.md
```

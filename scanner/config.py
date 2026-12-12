"""
스캐너 전체 파라미터. 튜닝은 여기만 건드립니다.

근거 메모 (2026-12-10 백테스트, STRONG BULL DIV 16건 / 보유 4~9일):
  - buffer(종가/지지선-1)와 수익률 스피어만 +0.676, 중위 +2.31% 기준 2분할 시 상위 8건 전승
  - RSI 35 미만 3건은 전패(-3.02%), RSI 42~50 구간이 평균 +5.12%로 최선
  - COMPRESSION 동반 4건은 평균 -1.78% / 승률 1/4 → 배제
  표본이 작습니다(n=16, 2주). 이 값들은 가설이고, data/*.csv 누적 후
  tools/validate.py 로 재검증해 갱신하는 것을 전제로 합니다.
"""
from __future__ import annotations

# ─── 유니버스 ────────────────────────────────────────────────
UNIVERSE_SOURCES = ("sp500", "nasdaq100")   # 합집합 후 중복 제거
TOP_N_PER_SECTOR = 50                       # 섹터별 시가총액 상위 N
# 아래 둘은 요청에 없던 조건이라 끕니다. 쓰려면 값만 넣으십시오.
MIN_DOLLAR_VOLUME = 0                       # 20일 평균 거래대금 하한(USD). 0=미적용
MIN_PRICE = 0                               # 저가주 배제 하한. 0=미적용
UNIVERSE_MAX_AGE_DAYS = 7                   # 캐시가 이보다 오래되면 재구성

# ─── 가격 데이터 ─────────────────────────────────────────────
HISTORY_DAYS = 400          # 지표 계산용 다운로드 기간(캘린더 일)
DOWNLOAD_BATCH = 60         # yfinance 배치 크기
MIN_BARS = 150              # 이보다 봉이 적으면 스킵

# ─── RSI ────────────────────────────────────────────────────
RSI_PERIOD = 14
RSI_MIN = 35.0              # 하한 (백테스트 근거: 35 미만 전패)
RSI_MAX = None              # 상한. 42~50이 최선이었으나 표본 부족 → 기본 미적용.
                            # 조이려면 55.0 정도부터 시험해 보십시오.

# ─── 회귀 지지선 ─────────────────────────────────────────────
SUPPORT_PRICE = "low"       # 회귀 대상: "low"(저가) 또는 "close"(종가)
SUPPORT_LOOKBACK = 60       # OLS 회귀 구간
SUPPORT_DEV_MODE = "downside"   # "downside" = 회귀선 아래 잔차 RMS / "std" = 전체 잔차 표준편차
SUPPORT_DEV_K = 1.0         # 지지선 = 회귀선(현재봉) - K * 편차

# ─── buffer (핵심 필터) ──────────────────────────────────────
BUFFER_MIN = 2.0            # 종가가 지지선 위로 최소 % ← 요청 조건
BUFFER_MAX = None           # 상한 미적용 (요청에 없던 조건). 쓰려면 12.0 등

# ─── 볼린저 / COMPRESSION ────────────────────────────────────
BB_PERIOD = 20
BB_K = 2.0
COMPRESSION_LOOKBACK = 120  # 밴드폭 백분위 산출 기간
COMPRESSION_PCTL = 25.0     # 밴드폭이 하위 N 백분위면 COMPRESSION
EXCLUDE_COMPRESSION = True  # 백테스트 근거로 배제

# ─── 강세 다이버전스 ─────────────────────────────────────────
PIVOT_LEFT = 3              # 피봇 저점 좌/우 확인 봉수
PIVOT_RIGHT = 3
DIV_LOOKBACK = 90           # 피봇 탐색 구간
DIV_MIN_SEP = 5             # 두 피봇 간 최소 간격(봉)
DIV_MAX_SEP = 60            # 최대 간격
DIV_RECENT_BARS = 5         # 두 번째 피봇이 최근 N봉 안에 있어야 유효
DIV_MIN_RSI_GAP = 2.0       # RSI 저점이 이만큼 높아야 다이버전스
DIV_STRONG_RSI_GAP = 5.0    # 이 이상이면 STRONG
REQUIRE_STRONG = True       # STRONG만 BUY

# ─── 쿨다운 ─────────────────────────────────────────────────
COOLDOWN_DAYS = 10          # 같은 티커 재시그널 금지(캘린더 일).
                            # 원 스캐너에 '쿨다운 통과' 컬럼이 있어 남겼습니다.
                            # 0 으로 두면 매일 중복 시그널이 나옵니다.

# ─── 운영 ───────────────────────────────────────────────────
DATA_DIR = "data"
SIGNALS_CSV = "data/signals.csv"      # BUY 누적
REJECTED_CSV = "data/rejected.csv"    # 탈락분 누적 (조건 검증용)
UNIVERSE_CSV = "data/universe.csv"
RUNLOG_CSV = "data/runlog.csv"
BENCHMARK = "SPY"

# 탈락분 기록 범위: 다이버전스는 떴지만 필터에서 걸린 종목만 남깁니다.
# 전 종목을 남기면 CSV가 하루 500행씩 불어납니다.
LOG_REJECTED_ONLY_IF_DIVERGENCE = True

# 짧은 스윙 기준 보유기간 (알림 문구 및 검증 기본값)
TARGET_HOLD_DAYS = (3, 5, 10)

# ─── 알림 ───────────────────────────────────────────────────
NOTIFY_ON_EMPTY = True      # 시그널 0건일 때도 메일 발송(파이프라인 생존 확인용)
NOTIFY_TOP_REJECTS = 8      # 메일 하단에 '아깝게 탈락'한 종목 N개 표기

# ─── 지지선 자동 캘리브레이션 ─────────────────────────────────
# data/reference/ 안의 기존 스캐너 출력 CSV 에 맞춰 SUPPORT_* 를 자동 역산합니다.
# 결과는 data/calibration.json 에 캐시되고 매 스캔에 자동 적용됩니다.
AUTOCAL_ENABLED = True
AUTOCAL_DIR = "data/reference"
AUTOCAL_CACHE = "data/calibration.json"
AUTOCAL_SUPPORT_KIND = "REGRESSION"   # 이 지지선 종류만 적합 대상
AUTOCAL_MAX_MAE = 1.0                 # 평균절대오차가 이보다 크면 경고 + 메일에 표기

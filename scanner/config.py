"""
BB Swing Scanner 설정.

구조:
  [A] 엔진 파라미터 — 원본 Colab 노트북 값. 건드리면 기존 스캐너와 결과가 달라집니다.
  [B] 필터 — 백테스트에서 나온 선별 조건. 여기가 튜닝 대상입니다.
  [C] 운영 — 경로, 알림.
"""
from __future__ import annotations

# ══════════ [A] 엔진 (원본 노트북 값 — 변경 금지) ══════════
P_LEFT, P_RIGHT = 3, 3
V_LOOKBACK, V_SMA_LEN = 100, 20
REG_LEN, REG_MULT = 50, 2.0
ATR_LEN, TOL_MULT, RSI_LEN = 14, 0.5, 14
LABEL_COOLDOWN = 5
DOWNLOAD_PERIOD = 'max'
ADJUST_DIVIDENDS = False
MODE = 'chart_reload'
CHART_START = None
CLOSE_BUFFER_MIN = 20
BATCH_SIZE = 25

# 유니버스: IWV(러셀3000 ETF) 보유 시장가치 기준 섹터별 상위 N
HOLDINGS_URL = 'https://www.ishares.com/us/products/239714/ishares-russell-3000-etf/latest-holdings.csv'
TOP_N = 50
SECTORS = {
    'Information Technology': '정보기술', 'Communication': '커뮤니케이션',
    'Consumer Discretionary': '경기소비재', 'Consumer Staples': '필수소비재',
    'Health Care': '헬스케어', 'Financials': '금융', 'Industrials': '산업재',
    'Energy': '에너지', 'Materials': '소재', 'Utilities': '유틸리티',
    'Real Estate': '부동산',
}
SELECT_SECTORS = []        # 비우면 전체 11개
ONLY_TICKERS = []          # 테스트용. 예: ['NKE','TSCO']

# ══════════ [B] 필터 (튜닝 대상) ══════════
# 근거: 2026-12-10 백테스트, STRONG BULL DIV 16건 / 보유 4~9일
#   buffer(종가/지지선-1) 와 수익률 스피어만 +0.676, 중위 분할 시 상위 8건 전승
#   RSI 35 미만 3건 전패(-3.02%)
#   COMPRESSION 동반 4건 평균 -1.78% / 승률 1/4
# 표본 16건·2주입니다. 확정된 엣지가 아니라 가설입니다.

BUFFER_MIN = 2.0     # 종가가 지지선 위로 최소 %
BUFFER_MAX = 8.0     # 기존 16건 최대가 +5.88% 였음. 넘으면 측정 이상으로 봅니다.
RSI_MIN = 35.0       # 하한
RSI_MAX = None       # 상한 미적용. 엔진이 이미 rsi<50 을 요구하므로 사실상 내장돼 있습니다.
EXCLUDE_COMPRESSION = True   # 라벨에 COMPRESSION 이 붙으면 제외

# 엔진 쿨다운(LABEL_COOLDOWN=5봉)을 통과한 신호만 대상으로 할지.
# False 로 두면 쿨다운에 막힌 raw_strong 까지 포함합니다.
REQUIRE_ENGINE_COOLDOWN = True

# 알림 대상 신호의 나이(거래일). 0 = 당일 발생분만.
# 노트북은 최근 10일을 보여주지만, 매일 도는 알림에서는 같은 신호가 반복됩니다.
SIGNAL_LOOKBACK_BARS = 0

# ══════════ [C] 운영 ══════════
DATA_DIR = "data"
SIGNALS_CSV = "data/signals.csv"      # BUY 누적
REJECTED_CSV = "data/rejected.csv"    # 신호는 떴으나 필터 탈락 — 조건 검증용
UNIVERSE_CSV = "data/universe.csv"
RUNLOG_CSV = "data/runlog.csv"
BENCHMARK = "SPY"

NOTIFY_ON_EMPTY = True      # 0건이어도 메일 발송(파이프라인 생존 확인)
NOTIFY_TOP_REJECTS = 8
TARGET_HOLD_DAYS = (3, 5, 10)

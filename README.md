# BB Swing Scanner

원본 Colab 노트북 **US_Sector_TOP50_STRONG_BULL_DIV** 의 판정 엔진을 그대로 옮기고,
그 위에 백테스트로 찾은 필터를 얹어 매일 자동 실행합니다.

## 무엇을 하는가

1. **유니버스** — iShares IWV(러셀 3000) 보유내역에서 11개 섹터별 시총 상위 50 → 약 550종목
2. **엔진** (`scanner/engine.py`) — 노트북 코드 1:1 이식. 손대지 마세요.
   - 지지선: PIVOT / VOLUME(거래량 프로파일) / REGRESSION 중 현재가에 가장 가까운 것
     (허용범위 `tol = 0.5 × ATR(14)`)
   - `STRONG BULL DIV` = 저가하락 & RSI상승 & 거래량감소 & 지지선 근접(2×tol) & RSI < 50
   - `COMPRESSION` = 지지선 밀착 + 일간 변동폭 < ATR + 거래량 < 20일 평균
   - 라벨 쿨다운 5봉 (모든 라벨 공통)
3. **필터** (`scanner/config.py` [B] 구간) — 16건 백테스트에서 나온 조건
   - `buffer 2.0 ~ 8.0%` · `RSI ≥ 35` · `COMPRESSION 배제`
   - buffer = 종가 / 지지선 − 1. 지지선에 딱 붙은 것보다 약간 떠 있는 쪽이 성적이 좋았습니다.
4. **알림** — Gmail SMTP로 BUY 목록 발송. 탈락분은 `data/rejected.csv` 에만 기록.

## 왜 이 필터인가

STRONG BULL DIV 16건(2026년 11~12월)을 12/9 종가로 측정한 결과입니다.

| 구분 | 건수 | 평균 | 승률 |
|---|---|---|---|
| BULL DIV 단독 | 12 | +4.53% | 75% |
| + COMPRESSION 동반 | 4 | −1.78% | 25% |
| RSI 25~35 | 3 | — | **0%** |
| RSI 42~50 | 7 | +5.12% | — |
| buffer 상위 8 | 8 | +7.43% | **8/8** |
| buffer 하위 8 | 8 | −1.53% | 2/8 |

buffer–수익률 스피어만 상관 **+0.676**.

**표본 16건입니다.** 통계적으로 확정된 엣지가 아닙니다. `tools/validate.py` 로
신호가 30건 이상 쌓인 뒤 재검증하세요. 숫자가 무너지면 필터를 버리는 게 맞습니다.

## 실행

| 워크플로 | 시점 | 용도 |
|---|---|---|
| `Verify Engine` | 수동 | 셀프테스트 + 원본 노트북 11건과 1:1 대조 |
| `BB Swing Scanner` | 평일 21:47 UTC | 본 스캔. 미국 동부 16:47 |

**코드를 고쳤으면 먼저 `Verify Engine` 을 돌리세요.** 2026-12-11 노트북 출력
11건(종가·RSI·지지선·지지선종류·라벨)과 전부 일치해야 정상입니다.

서머타임(3~11월)에는 `scan.yml` 의 cron 을 `47 20 * * 1-5` 로 바꾸세요.

### 수동 실행 입력값
- `lookback` — 0이면 확정 당일 신호만. 처음 돌릴 때 `10` 으로 주면 최근 2주 신호가 보입니다.
- `only` — `MSFT,NKE` 처럼 티커 지정. 디버깅용.
- `no_email` — 메일 생략.

### Secrets
`GMAIL_USER` (보내는 주소) · `GMAIL_APP_PASSWORD` (2단계인증 → 앱 비밀번호 16자) · `MAIL_TO` (받는 주소)

## 진입 기준 주의

이메일의 종가는 **신호가 발생한 날의 종가**입니다. 그 가격으로는 체결되지 않습니다.
실제 진입은 **다음 거래일 시가**이고, `validate.py` 도 그 기준으로 측정합니다.
백테스트의 종가→종가 수익률은 이 슬리피지만큼 낙관적입니다.

## 파일

```
scanner/engine.py     노트북 1:1 이식. 수정 금지
scanner/config.py     [A]엔진값(원본) [B]필터 [C]경로·알림
scanner/universe.py   IWV 보유내역 → 섹터별 TOP 50
scanner/scan.py       오케스트레이션 + 필터 적용
scanner/notify.py     Gmail 발송
tools/verify_engine.py  원본 노트북 출력과 대조
tools/selftest.py       네트워크 없이 로직 검증
tools/validate.py       쌓인 신호의 실제 성과 재검증
data/signals.csv        BUY 누적
data/rejected.csv       탈락 누적 (사유별)
data/universe.csv       유니버스 캐시 (IWV 수집 실패 시 폴백)
```

## 알려진 한계

- VOLUME 지지선은 원본 표본 16건 중 검증된 사례가 0건입니다 (전부 당일 발생분).
- `MODE='chart_reload'` 이므로 거래량 프로파일은 마지막 봉에서만 계산됩니다.
  과거 날짜를 다시 스캔하면 당시와 다른 값이 나올 수 있습니다.
- GitHub Actions 는 60일간 커밋이 없으면 cron 을 자동 중지합니다.

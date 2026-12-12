# BB Swing Scanner

S&P 500 ∪ NASDAQ-100 → 중복 제거 → 섹터별 시가총액 상위 50을 매 영업일 장마감 후 스캔해
조건을 통과한 종목만 **BUY** 로 이메일 발송합니다. 짧은 스윙(3~10거래일) 용도.

## 시그널 조건

| 조건 | 값 | 근거 |
|---|---|---|
| 강세 다이버전스 | 가격 LL + RSI HL, RSI gap ≥ 5 (STRONG) | 원 스캐너 로직 |
| buffer = 종가/지지선 − 1 | **≥ +2%** (상한 없음) | buffer–수익률 스피어만 +0.676, 중위 기준 2분할 시 상위 8건 전승 |
| RSI(14) | **≥ 35** | RSI 35 미만 3건 전패(평균 −3.02%) |
| COMPRESSION | **배제** | 동반 4건 평균 −1.78%, 승률 1/4 |
| 쿨다운 | 10일 | 중복 시그널 방지 |

> **이 조건은 n=16, 2주 구간에서 나온 가설입니다.** 확정된 엣지가 아닙니다.
> 그래서 이 스캐너는 BUY 뿐 아니라 **탈락분도 `data/rejected.csv` 에 기록**합니다.
> 두 달쯤 쌓이면 `tools/validate.py` 로 "그 필터가 실제로 손실을 막았는가"를 직접 검증할 수 있습니다.

## 설치 (3단계)

**1. 레포 생성**

```bash
git init bb-swing-scanner && cd bb-swing-scanner
# 이 파일들을 복사해 넣고
git add . && git commit -m "init"
git branch -M main
git remote add origin git@github.com:<your-id>/bb-swing-scanner.git
git push -u origin main
```

**2. Secrets 등록** — 레포 Settings → Secrets and variables → Actions → New repository secret

| 이름 | 값 |
|---|---|
| `GMAIL_USER` | 보내는 Gmail 주소 |
| `GMAIL_APP_PASSWORD` | Gmail **앱 비밀번호** (계정 비밀번호 아님) |
| `MAIL_TO` | 받을 주소 (생략하면 `GMAIL_USER` 로) |

앱 비밀번호는 Google 계정에서 2단계 인증을 켠 뒤 발급합니다 → https://myaccount.google.com/apppasswords

**3. 첫 실행** — Actions 탭 → `BB Swing Scanner` → Run workflow
→ `rebuild_universe` 체크 (유니버스 최초 구성, 시총 수집에 수 분)
→ `no_email` 체크해서 먼저 로그만 확인해 보는 것도 좋습니다.

이후 매 영업일 **21:47 UTC**(겨울 16:47 ET / 여름 17:47 ET)에 자동 실행됩니다.
정시·30분을 피한 이유는 GitHub Actions 가 :00 에 몰려 수십 분 지연되는 일이 흔해서입니다.

## 지지선 캘리브레이션 — 자동입니다

이 레포의 지지선 공식은 기존 스캐너와 다를 수 있습니다. 다르면 buffer 값이 어긋나
`buffer ≥ 2%` 기준이 무의미해지므로, **스캐너가 매번 스스로 맞춥니다.**

`data/reference/scanner_reference.csv` 에 기존 스캐너 출력 21행
(2026-11-25 ~ 12-09, `REGRESSION` 16행)이 이미 들어 있습니다. 첫 실행 때
`scanner/autocal.py` 가 `lookback × dev_mode × K` 112개 조합을 격자 탐색해
기존 지지선과 오차가 가장 작은 값을 찾고 `data/calibration.json` 에 캐시합니다.
이후 스캔은 그 값을 자동 적용합니다. 참조 CSV 가 바뀌지 않으면 재적합하지 않습니다.

적합 결과(오차 %, 표본 수)는 **매일 메일 하단에 표시**됩니다. 오차가 buffer 기준보다
크면 빨간 글씨로 "신뢰도 낮음"이 붙습니다. 직접 확인할 일은 없습니다.

```bash
python scanner/autocal.py           # 적합 결과만 보기
python scanner/scan.py --recalibrate  # 강제 재적합
```

**정확도를 높이는 방법 두 가지** (둘 다 선택입니다, 안 해도 돕니다)

1. 기존 스캐너 출력 CSV 를 `data/reference/` 에 더 떨어뜨리면 자동 포함됩니다.
   파일명 자유, 컬럼명은 한글/영문 자동 인식 (`data/reference/README.md` 참고).
   날짜가 다양할수록 적합이 정확해집니다.
2. 기존 스캐너의 지지선 계산 코드를 `scanner/indicators.py` 의
   `regression_support()` 에 그대로 붙이고 `config.py` 에서
   `AUTOCAL_ENABLED = False` 로 두면 추측이 아예 사라집니다.

## 검증

```bash
python tools/validate.py --with-rejected --basis oc   # 실전 기준(다음날 시가 진입)
python tools/validate.py --basis cc                   # 백테스트 기준(시그널일 종가 진입)
```

`--basis` 가 중요합니다. 장마감 후 계산이므로 **그 종가로는 체결되지 않습니다.**
실제 진입은 다음 거래일 시가이고, 그 갭이 백테스트와 실전의 차이입니다.
`validate.py` 는 갭 평균을 따로 출력해 백테스트가 얼마나 유리하게 잡혀 있었는지 보여줍니다.

출력 그룹: BUY 전체 / SPY 대비 초과 / buffer 분위 / RSI 구간 / 다이버전스 강도 /
BUY vs 탈락 / 탈락 사유별. 매주 토요일 `Forward Validation` 워크플로가 자동 실행됩니다.

## 파일

```
scanner/config.py        모든 파라미터 — 튜닝은 여기만
scanner/universe.py      S&P500 ∪ NDX100 → 중복 제거 → 섹터별 시총 top 50
scanner/indicators.py    RSI, 볼린저, 회귀지지선, 피봇저점, 강세다이버전스
scanner/scan.py          메인 스캔 → signals.csv / rejected.csv / 이메일
scanner/notify.py        Gmail SMTP
scanner/autocal.py       지지선 파라미터 자동 역산 (격자 탐색 + 캐시)
tools/calibrate.py       수동 캘리브레이션 점검용 (자동 적합으로 충분하면 불필요)
tools/validate.py        누적 데이터 포워드 검증
tools/selftest.py        네트워크 없이 로직 검증 (CI 전 점검용)
data/reference/          캘리브레이션 참조 데이터 (기존 스캐너 출력)
data/calibration.json    역산된 지지선 파라미터 캐시
data/universe.csv        유니버스 캐시 (7일 지나면 자동 재구성)
data/signals.csv         BUY 누적
data/rejected.csv        탈락 누적 (다이버전스 발생분만)
data/runlog.csv          실행 이력
```

## 알아두어야 할 한계

- **조건은 요청대로 3개뿐입니다.** buffer 상한·최소주가·최소거래대금은 `config.py` 에
  값만 넣으면 켜지지만 기본은 전부 꺼져 있습니다. 쿨다운 10일만 원 스캐너의
  '쿨다운 통과' 컬럼을 보고 남겼습니다 — 0 으로 두면 매일 중복 시그널이 나옵니다.
- **섹터별 상위 50은 약한 필터입니다.** S&P500 기준 IT·금융·산업재·헬스케어만 일부 잘리고
  나머지 섹터는 전부 통과합니다(총 480~500종목). 더 좁히려면 `TOP_N_PER_SECTOR` 를 20~30으로.
- **유니버스 생존편향.** 현재 지수 구성원만 봅니다. 과거 편출 종목이 빠져 있어
  장기 백테스트에는 쓸 수 없습니다. 포워드 기록은 영향 없습니다.
- **청산 규칙이 없습니다.** 지금은 진입 시그널만 냅니다. 손절·목표가는
  `validate.py` 로 보유기간별 분포를 본 뒤 정하는 게 순서입니다.
- **RSI 상한 미적용.** 표본에서는 RSI 42~50이 최선(+5.12%)이었지만 n=7 이라
  `RSI_MAX = None` 으로 두었습니다. 누적 후 판단하십시오.
- 위키백과 표 레이아웃이 바뀌면 `universe.py` 가 실패합니다. 그 경우 캐시된
  `data/universe.csv` 가 그대로 쓰이므로 스캔 자체는 계속 돕니다.

## 로컬 실행

```bash
pip install -r requirements.txt
python tools/selftest.py                           # 네트워크 없이 로직 점검 (25개 항목)
python scanner/autocal.py                          # 지지선 적합 결과 확인
python scanner/scan.py --rebuild-universe --no-email
```

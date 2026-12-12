# 참조 데이터 (자동 캘리브레이션용)

여기 있는 CSV 에 맞춰 `scanner/autocal.py` 가 지지선 파라미터
(`SUPPORT_LOOKBACK` / `SUPPORT_DEV_MODE` / `SUPPORT_DEV_K`) 를 자동으로 역산합니다.
결과는 `data/calibration.json` 에 캐시되고 매 스캔에 자동 적용됩니다.

`scanner_reference.csv` 는 기존 스캐너 출력 2건(2026-11-25 ~ 12-09)에서 추출한 21행입니다.
적합에는 `지지선 종류 = REGRESSION` 인 16행만 사용합니다.

## 정확도를 높이려면

기존 스캐너 출력을 이 폴더에 더 떨어뜨리면 자동으로 포함됩니다. 파일명은 자유,
컬럼만 아래 중 하나씩 있으면 됩니다(한글/영문 자동 인식).

| 필요 | 허용 컬럼명 |
|---|---|
| 티커 | `티커` `ticker` `symbol` |
| 날짜 | `기준일` `발생일` `date` `session` |
| 종가 | `종가` `close` `현재가` |
| 지지선 | `지지선` `support` |
| 지지선 종류 (선택) | `지지선 종류` `지지선종류` `support_kind` |
| RSI (선택) | `RSI` `rsi` |

표본이 많을수록 적합이 정확해집니다. 특히 **서로 다른 날짜**가 많으면 좋습니다.

## 더 확실한 방법

기존 스캐너의 지지선 계산 코드를 그대로 쓰는 것입니다.
`scanner/indicators.py` 의 `regression_support()` 본문을 교체하고
`config.py` 에서 `AUTOCAL_ENABLED = False` 로 두면 적합 과정이 생략됩니다.

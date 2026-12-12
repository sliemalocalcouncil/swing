"""
이식한 엔진이 원본 Colab 노트북과 같은 값을 내는지 1:1 대조합니다.

정답지는 2026-12-11 확정 일봉 기준 노트북 실행 결과 11건입니다.
asof 를 그 날짜로 고정해 재현하므로, 나중에 돌려도 같은 값이 나와야 합니다.

  python tools/verify_engine.py            # 엔진 대조
  python tools/verify_engine.py --filters  # 필터 적용 결과까지
"""
from __future__ import annotations
import os
import sys
import argparse

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from scanner import config as cfg   # noqa: E402
from scanner import engine          # noqa: E402

ASOF = pd.Timestamp("2026-12-11")

# 노트북 출력 원문 (티커, 발생일, 종가, RSI, 지지선, 지지선종류, 라벨)
REF = [
 ("MRVL", "2026-12-11", 148.860001, 44.956218, 149.907251, "VOLUME",     "STRONG BULL DIV | COMPRESSION"),
 ("REXR", "2026-12-11",  35.330002, 38.787851,  34.554923, "REGRESSION", "STRONG BULL DIV"),
 ("PRU",  "2026-12-09", 117.650002, 43.437981, 115.053930, "REGRESSION", "STRONG BULL DIV"),
 ("AMP",  "2026-12-08", 494.809998, 44.955963, 484.922129, "REGRESSION", "STRONG BULL DIV"),
 ("BURL", "2026-12-08", 221.300003, 36.792119, 217.229996, "PIVOT",      "STRONG BULL DIV | COMPRESSION"),
 ("NKE",  "2026-12-08",  34.380001, 41.743427,  33.057696, "REGRESSION", "STRONG BULL DIV"),
 ("TSCO", "2026-12-08",  34.970001, 39.787238,  33.729954, "REGRESSION", "STRONG BULL DIV"),
 ("HCA",  "2026-12-03", 461.929993, 43.871887, 448.679779, "REGRESSION", "STRONG BULL DIV"),
 ("WSM",  "2026-12-03", 192.949997, 27.151792, 191.536115, "REGRESSION", "STRONG BULL DIV"),
 ("MSFT", "2026-12-02", 476.540009, 34.875412, 468.835422, "REGRESSION", "STRONG BULL DIV | COMPRESSION"),
 ("VRTX", "2026-12-01", 519.729980, 44.580748, 507.144267, "REGRESSION", "STRONG BULL DIV"),
]
TOL_PRICE, TOL_RSI = 1e-4, 1e-4   # 상대/절대 허용오차


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--filters", action="store_true")
    a = ap.parse_args()

    tickers = sorted({r[0] for r in REF})
    print(f"asof {ASOF.date()} 고정 · {len(tickers)}종목 대조\n")
    raw = engine.download(tickers)

    ok = bad = miss = 0
    rows = []
    print(f"{'티커':<6}{'발생일':<12}{'항목':<8}{'원본':>14}{'이식':>14}  판정")
    print("-" * 68)
    for tk, dstr, c_ref, rsi_ref, sup_ref, src_ref, lab_ref in REF:
        try:
            df = engine.normalize(raw, tk, ASOF)
            d = engine.compute_signals(df)
        except Exception as e:
            print(f"{tk:<6}{dstr:<12}  계산 실패: {e}")
            miss += 1
            continue
        ts = pd.Timestamp(dstr)
        if ts not in d.index:
            print(f"{tk:<6}{dstr:<12}  해당 일자 없음")
            miss += 1
            continue
        row = d.loc[ts]
        checks = [
            ("종가", float(row.Close), c_ref, TOL_PRICE),
            ("RSI", float(row.RSI), rsi_ref, TOL_RSI),
            ("지지선", float(row.master_support), sup_ref, TOL_PRICE),
        ]
        local_ok = True
        for name, got, exp, tol in checks:
            good = abs(got - exp) <= max(tol, abs(exp) * tol)
            local_ok &= good
            if not good:
                print(f"{tk:<6}{dstr:<12}{name:<8}{exp:>14.6f}{got:>14.6f}  불일치")
        if str(row.support_source) != src_ref:
            print(f"{tk:<6}{dstr:<12}{'종류':<8}{src_ref:>14}{str(row.support_source):>14}  불일치")
            local_ok = False
        if str(row.labels) != lab_ref:
            print(f"{tk:<6}{dstr:<12}{'라벨':<8}  원본 [{lab_ref}] / 이식 [{row.labels}]  불일치")
            local_ok = False
        if local_ok:
            ok += 1
            print(f"{tk:<6}{dstr:<12}{'전체':<8}{'':>14}{'':>14}  일치")
        else:
            bad += 1
        rows.append(dict(ticker=tk, date=dstr, close=float(row.Close), rsi=float(row.RSI),
                         support=float(row.master_support), source=str(row.support_source),
                         labels=str(row.labels)))

    print("-" * 68)
    print(f"일치 {ok} / 불일치 {bad} / 확인불가 {miss}  (총 {len(REF)})")
    if bad == 0 and miss == 0:
        print("\n엔진 이식 검증 통과 — 원본과 동일한 값을 냅니다.")
    else:
        print("\n불일치가 있습니다. engine.py 가 원본과 어긋났거나 가격 데이터가 바뀌었습니다.")

    if a.filters and rows:
        print(f"\n{'='*68}\n필터 적용 결과 (buffer {cfg.BUFFER_MIN}~{cfg.BUFFER_MAX}%, "
              f"RSI ≥ {cfg.RSI_MIN}, COMPRESSION 배제)")
        print(f"{'티커':<6}{'buffer':>9}{'RSI':>7}  판정")
        print("-" * 46)
        npass = 0
        for r in rows:
            buf = (r["close"] / r["support"] - 1) * 100
            if cfg.EXCLUDE_COMPRESSION and "COMPRESSION" in r["labels"]:
                v = "제외 (COMPRESSION)"
            elif buf < cfg.BUFFER_MIN:
                v = f"제외 (buffer < {cfg.BUFFER_MIN}%)"
            elif cfg.BUFFER_MAX is not None and buf > cfg.BUFFER_MAX:
                v = f"제외 (buffer > {cfg.BUFFER_MAX}%)"
            elif r["rsi"] < cfg.RSI_MIN:
                v = f"제외 (RSI < {cfg.RSI_MIN})"
            else:
                v = "BUY"; npass += 1
            print(f"{r['ticker']:<6}{buf:>8.2f}%{r['rsi']:>7.1f}  {v}")
        print("-" * 46)
        print(f"{len(rows)}건 중 {npass}건 통과")
    return 0 if (bad == 0 and miss == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())

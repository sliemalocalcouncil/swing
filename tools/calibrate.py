"""
기존 스캐너 출력에 맞춰 지지선/RSI 파라미터를 역산합니다.

이 레포의 지지선 공식(저가 OLS 회귀 - K*하방편차)은 기존 스캐너와 다를 수 있습니다.
다르면 buffer 값이 어긋나 'buffer >= 2%' 기준이 무의미해집니다. 그래서 먼저 맞춥니다.

입력 CSV 는 최소 다음 컬럼이 있어야 합니다(한글/영문 자동 인식):
  티커|ticker, 발생일|기준일|date, 종가|close, 지지선|support, (선택) RSI|rsi

  python tools/calibrate.py prev_scanner_output.csv
  python tools/calibrate.py out.csv --grid      # 파라미터 격자 탐색
"""
from __future__ import annotations
import os, sys, argparse, itertools
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scanner"))
import indicators as ind  # noqa

ALIAS = {
    "ticker": ["티커", "ticker", "symbol", "종목코드"],
    "date":   ["발생일", "기준일", "date", "일자", "session"],
    "close":  ["종가", "close", "현재가"],
    "support":["지지선", "support", "BB 하단", "BB하단", "bb_lower"],
    "rsi":    ["RSI", "rsi", "RSI(14)"],
}


def normalize(df: pd.DataFrame) -> pd.DataFrame:
    cols = {}
    for std, cands in ALIAS.items():
        for c in df.columns:
            if str(c).strip() in cands:
                cols[std] = c
                break
    missing = {"ticker", "date", "close", "support"} - set(cols)
    if missing:
        raise SystemExit(f"필수 컬럼 없음: {missing}\n보유 컬럼: {list(df.columns)}")
    out = df[[cols[k] for k in cols]].copy()
    out.columns = list(cols.keys())
    out["date"] = pd.to_datetime(out["date"]).dt.normalize()
    out["ticker"] = out["ticker"].astype(str).str.strip().str.upper().str.replace(".", "-", regex=False)
    return out.dropna(subset=["ticker", "date", "close", "support"])


def fetch(tickers, start):
    import yfinance as yf
    out = {}
    for i in range(0, len(tickers), 60):
        b = tickers[i:i+60]
        raw = yf.download(b, start=(start - pd.Timedelta(days=400)).date(),
                          interval="1d", auto_adjust=False, group_by="ticker",
                          threads=True, progress=False)
        if raw is None or raw.empty:
            continue
        for t in b:
            try:
                d = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
            except KeyError:
                continue
            d = d.dropna(subset=["Close", "Low"])
            if len(d):
                out[t] = d
    return out


def score(ref: pd.DataFrame, px: dict, lookback: int, mode: str, k: float):
    """기존 지지선 대비 상대오차(%)의 중위/평균절대값."""
    errs, n = [], 0
    for _, r in ref.iterrows():
        d = px.get(r["ticker"])
        if d is None:
            continue
        idx = d.index.normalize()
        pos = int(np.searchsorted(idx.values, r["date"].to_datetime64()))
        if pos >= len(d) or idx[pos] != r["date"] or pos < lookback:
            continue
        mine = ind.regression_support(d["Low"].iloc[:pos+1], lookback, mode, k)
        if not np.isfinite(mine) or mine <= 0:
            continue
        errs.append((mine / float(r["support"]) - 1) * 100)
        n += 1
    if not errs:
        return None
    e = np.array(errs)
    return dict(n=n, bias=float(np.mean(e)), mae=float(np.mean(np.abs(e))),
                med=float(np.median(e)), p90=float(np.percentile(np.abs(e), 90)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--grid", action="store_true", help="파라미터 격자 탐색")
    a = ap.parse_args()

    raw = pd.read_csv(a.csv, sep=None, engine="python")
    ref = normalize(raw)
    print(f"참조 {len(ref)}행, {ref['date'].min().date()} ~ {ref['date'].max().date()}")
    px = fetch(sorted(ref["ticker"].unique()), ref["date"].min())
    print(f"가격 확보 {len(px)}종목\n")

    # 종가 일치 확인 — 여기서 틀리면 분할/통화 문제입니다
    hits = miss = 0
    for _, r in ref.iterrows():
        d = px.get(r["ticker"])
        if d is None:
            continue
        idx = d.index.normalize()
        pos = int(np.searchsorted(idx.values, r["date"].to_datetime64()))
        if pos < len(d) and idx[pos] == r["date"]:
            if abs(float(d["Close"].iloc[pos]) / float(r["close"]) - 1) < 0.002:
                hits += 1
            else:
                miss += 1
                if miss <= 5:
                    print(f"  [종가 불일치] {r['ticker']} {r['date'].date()}: "
                          f"CSV {r['close']} vs yfinance {float(d['Close'].iloc[pos]):.2f}")
    print(f"종가 일치 {hits} / 불일치 {miss}"
          + ("  ← 불일치가 많으면 분할 미조정 의심" if miss > hits * 0.1 else "  ← 가격 소스 정합")) 

    if "rsi" in ref.columns:
        de = []
        for _, r in ref.iterrows():
            d = px.get(r["ticker"])
            if d is None or not np.isfinite(r.get("rsi", np.nan)):
                continue
            idx = d.index.normalize()
            pos = int(np.searchsorted(idx.values, r["date"].to_datetime64()))
            if pos < len(d) and idx[pos] == r["date"]:
                mine = float(ind.rsi(d["Close"].iloc[:pos+1]).iloc[-1])
                if np.isfinite(mine):
                    de.append(mine - float(r["rsi"]))
        if de:
            de = np.array(de)
            print(f"\nRSI(14) 차이: n={len(de)} 평균 {de.mean():+.2f} / "
                  f"중위 {np.median(de):+.2f} / 최대절대 {np.abs(de).max():.2f}")
            print("  → |차이| 0.5 이내면 동일 구현(Wilder)으로 봐도 됩니다.")

    print("\n지지선 파라미터 적합도 (제 공식 vs 기존 지지선, 상대오차 %)")
    if a.grid:
        combos = itertools.product([40, 50, 60, 80, 100], ["downside", "std"], [0.5, 0.75, 1.0, 1.25, 1.5, 2.0])
    else:
        combos = itertools.product([60], ["downside", "std"], [0.75, 1.0, 1.25])
    rows = []
    for lb, mode, k in combos:
        s = score(ref, px, lb, mode, k)
        if s:
            rows.append(dict(lookback=lb, mode=mode, k=k, **s))
    if not rows:
        print("  비교 가능한 행이 없습니다.")
        return 1
    res = pd.DataFrame(rows).sort_values("mae")
    print(res.to_string(index=False, float_format=lambda v: f"{v:7.3f}"))
    b = res.iloc[0]
    print(f"\n최적: SUPPORT_LOOKBACK={int(b['lookback'])}  "
          f"SUPPORT_DEV_MODE=\"{b['mode']}\"  SUPPORT_DEV_K={b['k']}")
    print(f"  평균절대오차 {b['mae']:.2f}%  편향 {b['bias']:+.2f}%  n={int(b['n'])}")
    if b["mae"] > 1.0:
        print("\n  경고: 오차가 1%p 를 넘습니다. buffer 기준(2%)과 같은 자릿수라")
        print("  BUFFER_MIN 을 그대로 쓰면 의미가 흐려집니다. 기존 스캐너의 지지선")
        print("  산출 코드를 indicators.regression_support 에 직접 옮기는 편이 낫습니다.")
    else:
        print("\n  오차가 buffer 기준보다 충분히 작습니다. config 에 위 값을 반영하십시오.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

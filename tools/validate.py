"""
누적된 signals.csv / rejected.csv 로 조건을 재검증합니다.
스캐너가 쌓은 데이터만 쓰므로 별도 백테스트 데이터가 필요 없습니다.

  python tools/validate.py                 # BUY 시그널 검증
  python tools/validate.py --with-rejected # 탈락분까지 포함해 필터 효용 비교
  python tools/validate.py --min-n 20      # 표본 N 미달 그룹은 숨김
"""
from __future__ import annotations
import os
import sys
import argparse
import statistics as st

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scanner"))
import config as cfg  # noqa: E402

HORIZONS = (1, 3, 5, 10, 20)


def load() -> pd.DataFrame:
    frames = []
    if os.path.exists(cfg.SIGNALS_CSV):
        a = pd.read_csv(cfg.SIGNALS_CSV); a["group"] = "BUY"; frames.append(a)
    if os.path.exists(cfg.REJECTED_CSV):
        b = pd.read_csv(cfg.REJECTED_CSV); b["group"] = "REJECT"; frames.append(b)
    if not frames:
        raise SystemExit("누적 데이터가 없습니다. 스캐너를 며칠 돌린 뒤 실행하십시오.")
    df = pd.concat(frames, ignore_index=True)
    df["session"] = pd.to_datetime(df["session"]).dt.normalize()
    return df


def fetch(tickers: list[str], start: pd.Timestamp) -> dict[str, pd.DataFrame]:
    import yfinance as yf
    out: dict[str, pd.DataFrame] = {}
    lo = (start - pd.Timedelta(days=10)).date()
    for i in range(0, len(tickers), 60):
        batch = tickers[i:i + 60]
        raw = yf.download(batch, start=lo, interval="1d", auto_adjust=False,
                          group_by="ticker", threads=True, progress=False)
        if raw is None or raw.empty:
            continue
        for t in batch:
            try:
                d = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
            except KeyError:
                continue
            d = d.dropna(subset=["Close"])
            if len(d):
                out[t] = d
    return out


def forward(px: dict[str, pd.DataFrame], ticker: str, session: pd.Timestamp) -> dict:
    """종가 기준 / 다음날 시가 기준 두 가지로 N거래일 수익률."""
    res: dict[str, float | None] = {}
    d = px.get(ticker)
    if d is None:
        return res
    idx = d.index.normalize()
    pos = int(np.searchsorted(idx.values, session.to_datetime64()))
    if pos >= len(d) or idx[pos] != session:
        return res
    entry_c = float(d["Close"].iloc[pos])
    entry_o = float(d["Open"].iloc[pos + 1]) if pos + 1 < len(d) else float("nan")
    res["gap_pct"] = (entry_o / entry_c - 1) * 100 if np.isfinite(entry_o) else None
    for h in HORIZONS:
        j = pos + h
        if j >= len(d):
            res[f"cc_{h}"] = res[f"oc_{h}"] = None
            continue
        ex = float(d["Close"].iloc[j])
        res[f"cc_{h}"] = (ex / entry_c - 1) * 100
        res[f"oc_{h}"] = (ex / entry_o - 1) * 100 if np.isfinite(entry_o) else None
    return res


def summarize(sub: pd.DataFrame, label: str, min_n: int, basis: str) -> None:
    cols = [f"{basis}_{h}" for h in HORIZONS]
    have = sub[cols[1]].notna().sum() if len(sub) else 0
    if len(sub) < min_n:
        print(f"  {label:<30} n={len(sub):<4} (표본 부족, 생략)")
        return
    parts = []
    for h, c in zip(HORIZONS, cols):
        v = sub[c].dropna()
        if len(v) < min_n:
            parts.append(f"+{h}d    n/a   ")
            continue
        wr = (v > 0).mean() * 100
        parts.append(f"+{h}d {v.mean():+6.2f}% {wr:3.0f}%")
    print(f"  {label:<30} n={len(sub):<4} " + " | ".join(parts))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--with-rejected", action="store_true")
    ap.add_argument("--min-n", type=int, default=5)
    ap.add_argument("--basis", choices=["cc", "oc"], default="oc",
                    help="cc=시그널일 종가 진입(백테스트) / oc=다음날 시가 진입(실전)")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    df = load()
    if not a.with_rejected:
        df = df[df["group"] == "BUY"].copy()
    if df.empty:
        raise SystemExit("대상 행이 없습니다.")

    need = sorted(set(df["ticker"].astype(str)) | {cfg.BENCHMARK})
    print(f"가격 수집: {len(need)}종목, {df['session'].min().date()} 이후...")
    px = fetch(need, df["session"].min())

    recs = []
    for _, r in df.iterrows():
        f = forward(px, str(r["ticker"]), r["session"])
        b = forward(px, cfg.BENCHMARK, r["session"])
        rec = r.to_dict()
        rec.update(f)
        for h in HORIZONS:
            for basis in ("cc", "oc"):
                k = f"{basis}_{h}"
                if f.get(k) is not None and b.get(k) is not None:
                    rec[f"ex_{basis}_{h}"] = f[k] - b[k]
        recs.append(rec)
    res = pd.DataFrame(recs)

    bas = a.basis
    name = "다음날 시가 진입(실전)" if bas == "oc" else "시그널일 종가 진입(백테스트)"
    print(f"\n{'='*118}\n기준: {name}   세션 {res['session'].min().date()} ~ {res['session'].max().date()}\n{'='*118}")

    buy = res[res["group"] == "BUY"]
    print("\n[BUY 전체]")
    summarize(buy, "BUY", a.min_n, bas)
    if "gap_pct" in buy and buy["gap_pct"].notna().any():
        g = buy["gap_pct"].dropna()
        print(f"  → 종가→다음시가 갭 평균 {g.mean():+.2f}%  중위 {g.median():+.2f}%  "
              f"(백테스트가 이만큼 유리하게 잡혀 있었습니다)")

    print("\n[SPY 대비 초과수익]")
    ex = [f"ex_{bas}_{h}" for h in HORIZONS]
    if len(buy) >= a.min_n:
        parts = []
        for h, c in zip(HORIZONS, ex):
            v = buy[c].dropna() if c in buy else pd.Series(dtype=float)
            parts.append(f"+{h}d {v.mean():+6.2f}%p {(v>0).mean()*100:3.0f}%" if len(v) >= a.min_n else f"+{h}d    n/a   ")
        print(f"  {'BUY':<30} n={len(buy):<4} " + " | ".join(parts))

    if len(buy) >= a.min_n * 2:
        print("\n[buffer 분위]")
        q = buy["buffer_pct"].quantile([.5]).iloc[0]
        summarize(buy[buy["buffer_pct"] >= q], f"buffer 상위 (≥{q:.2f}%)", a.min_n, bas)
        summarize(buy[buy["buffer_pct"] < q], f"buffer 하위 (<{q:.2f}%)", a.min_n, bas)
        print("\n[RSI 구간]")
        for lo, hi in [(35, 42), (42, 50), (50, 101)]:
            summarize(buy[(buy["rsi"] >= lo) & (buy["rsi"] < hi)], f"RSI {lo}~{hi}", a.min_n, bas)
        print("\n[RSI gap(다이버전스 강도)]")
        m = buy["div_rsi_gap"].median()
        summarize(buy[buy["div_rsi_gap"] >= m], f"gap 상위 (≥{m:.1f})", a.min_n, bas)
        summarize(buy[buy["div_rsi_gap"] < m], f"gap 하위 (<{m:.1f})", a.min_n, bas)

    if a.with_rejected:
        rej = res[res["group"] == "REJECT"]
        print("\n[필터 효용 — BUY vs 탈락]")
        summarize(buy, "BUY (조건 통과)", a.min_n, bas)
        summarize(rej, "REJECT (전체 탈락)", a.min_n, bas)
        print("\n[탈락 사유별 — 그 필터가 실제로 손실을 막았는가]")
        rej = rej.copy()
        rej["reason"] = rej["reject_reason"].astype(str).str.replace(r"\(.*\)", "", regex=True)
        for reason, g in sorted(rej.groupby("reason"), key=lambda kv: -len(kv[1])):
            summarize(g, reason, a.min_n, bas)

    if a.out:
        res.to_csv(a.out, index=False)
        print(f"\n상세 저장: {a.out}")
    print("\n주의: 모든 수치는 누적 표본 기준입니다. 각 그룹 n이 30 이상이 되기 전의 "
          "순위는 뒤집히기 쉽습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

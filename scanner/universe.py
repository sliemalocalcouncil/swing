"""유니버스 구성: S&P500 ∪ NASDAQ-100 → 중복 제거 → 섹터별 시가총액 상위 N."""
from __future__ import annotations
import io
import os
import time
import datetime as dt

import pandas as pd
import requests

SP500_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
NDX_URL = "https://en.wikipedia.org/wiki/Nasdaq-100"
UA = {"User-Agent": "Mozilla/5.0 (compatible; bb-swing-scanner/1.0)"}


def _yf_symbol(s: str) -> str:
    """BRK.B -> BRK-B 처럼 yfinance 표기로."""
    return str(s).strip().upper().replace(".", "-")


def _read_tables(url: str) -> list[pd.DataFrame]:
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    return pd.read_html(io.StringIO(r.text))


def fetch_sp500() -> pd.DataFrame:
    for t in _read_tables(SP500_URL):
        cols = {str(c).strip() for c in t.columns}
        if {"Symbol", "GICS Sector"} <= cols:
            out = t[["Symbol", "Security", "GICS Sector"]].copy()
            out.columns = ["ticker", "name", "sector"]
            out["ticker"] = out["ticker"].map(_yf_symbol)
            out["src"] = "sp500"
            return out.dropna(subset=["ticker"])
    raise RuntimeError("S&P500 표를 찾지 못했습니다 (위키 레이아웃 변경 가능).")


def fetch_nasdaq100() -> pd.DataFrame:
    for t in _read_tables(NDX_URL):
        cols = {str(c).strip() for c in t.columns}
        tick_col = "Ticker" if "Ticker" in cols else ("Symbol" if "Symbol" in cols else None)
        if tick_col and ("GICS Sector" in cols or "Sector" in cols):
            sec_col = "GICS Sector" if "GICS Sector" in cols else "Sector"
            name_col = "Company" if "Company" in cols else tick_col
            out = t[[tick_col, name_col, sec_col]].copy()
            out.columns = ["ticker", "name", "sector"]
            out["ticker"] = out["ticker"].map(_yf_symbol)
            out["src"] = "ndx100"
            return out.dropna(subset=["ticker"])
    raise RuntimeError("NASDAQ-100 표를 찾지 못했습니다 (위키 레이아웃 변경 가능).")


def fetch_market_caps(tickers: list[str], prev: dict[str, float] | None = None,
                      sleep: float = 0.0) -> dict[str, float]:
    """
    yfinance fast_info 로 시가총액 수집. 실패한 티커는 이전 캐시값 → 그래도 없으면 NaN.
    NaN 은 필터에서 '제외'가 아니라 '순위 맨 뒤'로만 처리합니다(종목이 조용히 사라지지 않게).
    """
    import yfinance as yf
    prev = prev or {}
    caps: dict[str, float] = {}
    for i, t in enumerate(tickers, 1):
        cap = float("nan")
        try:
            fi = yf.Ticker(t).fast_info
            v = fi.get("market_cap") if hasattr(fi, "get") else getattr(fi, "market_cap", None)
            if v:
                cap = float(v)
        except Exception:
            pass
        if not (cap == cap) and t in prev:   # NaN check
            cap = prev[t]
        caps[t] = cap
        if sleep:
            time.sleep(sleep)
        if i % 50 == 0:
            print(f"  시가총액 {i}/{len(tickers)}", flush=True)
    return caps


def build(cfg, force: bool = False) -> pd.DataFrame:
    """유니버스를 구성해 CSV로 저장하고 반환. 캐시가 신선하면 그대로 사용."""
    path = cfg.UNIVERSE_CSV
    if not force and os.path.exists(path):
        age = (dt.datetime.now(dt.timezone.utc)
               - dt.datetime.fromtimestamp(os.path.getmtime(path), dt.timezone.utc)).days
        if age <= cfg.UNIVERSE_MAX_AGE_DAYS:
            print(f"유니버스 캐시 사용 ({age}일 전)")
            return pd.read_csv(path)

    frames = []
    if "sp500" in cfg.UNIVERSE_SOURCES:
        frames.append(fetch_sp500())
    if "nasdaq100" in cfg.UNIVERSE_SOURCES:
        frames.append(fetch_nasdaq100())
    raw = pd.concat(frames, ignore_index=True)

    # ── 중복 제거: 같은 티커는 1행만. 출처는 합쳐 표기 ──
    srcs = raw.groupby("ticker")["src"].apply(lambda s: "+".join(sorted(set(s))))
    uni = raw.drop_duplicates(subset=["ticker"], keep="first").set_index("ticker")
    uni["src"] = srcs
    uni = uni.reset_index()
    uni["sector"] = uni["sector"].astype(str).str.strip()
    print(f"합집합 {len(raw)}행 → 중복 제거 {len(uni)}종목")

    prev = {}
    if os.path.exists(path):
        old = pd.read_csv(path)
        if "market_cap" in old.columns:
            prev = dict(zip(old["ticker"], old["market_cap"]))
    print("시가총액 수집 중 (주 1회만 실행됩니다)...")
    caps = fetch_market_caps(uni["ticker"].tolist(), prev)
    uni["market_cap"] = uni["ticker"].map(caps)

    # ── 섹터별 시가총액 상위 N ──
    uni = uni.sort_values(["sector", "market_cap"], ascending=[True, False], na_position="last")
    uni["sector_rank"] = uni.groupby("sector").cumcount() + 1
    kept = uni[uni["sector_rank"] <= cfg.TOP_N_PER_SECTOR].copy()

    print(f"섹터별 상위 {cfg.TOP_N_PER_SECTOR} 적용 → {len(kept)}종목")
    for s, g in kept.groupby("sector"):
        print(f"  {s:<24} {len(g):>3}")

    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    kept["built_at"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    kept.to_csv(path, index=False)
    return kept


if __name__ == "__main__":
    import sys, config as cfg  # noqa
    build(cfg, force="--force" in sys.argv)

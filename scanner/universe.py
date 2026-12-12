"""유니버스 구성: S&P500 ∪ NASDAQ-100 → 중복 제거 → 섹터별 시가총액 상위 N.

주의: 위키백과 두 페이지는 섹터 분류 체계가 다릅니다.
  S&P500   → GICS Sector  (Information Technology, Health Care, ...)
  NASDAQ100 → ICB Industry (Technology, Telecommunications, ...)
섞이면 같은 섹터가 두 버킷으로 갈라지므로 전부 GICS 명칭으로 정규화합니다.
"""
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

TICKER_COLS = ("Symbol", "Ticker", "Ticker symbol")
SECTOR_COLS = ("GICS Sector", "ICB Industry", "Sector", "Industry", "ICB Sector")
NAME_COLS = ("Security", "Company", "Company name")

# ICB / yfinance(Morningstar) → GICS 정규화
SECTOR_MAP = {
    # ICB
    "technology": "Information Technology",
    "telecommunications": "Communication Services",
    "basic materials": "Materials",
    "consumer discretionary": "Consumer Discretionary",
    "consumer staples": "Consumer Staples",
    "health care": "Health Care",
    "industrials": "Industrials",
    "financials": "Financials",
    "energy": "Energy",
    "utilities": "Utilities",
    "real estate": "Real Estate",
    # yfinance
    "healthcare": "Health Care",
    "financial services": "Financials",
    "consumer cyclical": "Consumer Discretionary",
    "consumer defensive": "Consumer Staples",
    "communication services": "Communication Services",
    # GICS 그대로
    "information technology": "Information Technology",
    "materials": "Materials",
}


def norm_sector(s) -> str:
    key = str(s).strip().lower()
    return SECTOR_MAP.get(key, str(s).strip() or "Unknown")


def _yf_symbol(s: str) -> str:
    """BRK.B -> BRK-B 처럼 yfinance 표기로."""
    return str(s).strip().upper().replace(".", "-")


def _read_tables(url: str) -> list[pd.DataFrame]:
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    return pd.read_html(io.StringIO(r.text))


TICKER_RE = r"^[A-Z][A-Z0-9.\-]{0,6}$"


def _flat(c) -> str:
    """MultiIndex 컬럼도 문자열 하나로."""
    if isinstance(c, tuple):
        parts = [str(x).strip() for x in c if str(x).strip() and "Unnamed" not in str(x)]
        seen, uniq = set(), []
        for x in parts:
            if x not in seen:
                seen.add(x); uniq.append(x)
        return " ".join(uniq)
    return str(c).strip()


def _pick(cols: dict[str, object], candidates) -> object | None:
    for c in candidates:
        if c in cols:
            return cols[c]
    return None


def _ticker_col(t: pd.DataFrame, cols: dict[str, object]):
    """컬럼명이 아니라 '내용'으로 티커 컬럼을 찾습니다. 위키 헤더가 바뀌어도 버팁니다."""
    named = _pick(cols, TICKER_COLS)
    cands = ([named] if named is not None else []) + [c for c in t.columns if c is not named]
    best, best_hit = None, 0.0
    for c in cands:
        v = t[c].astype(str).str.strip().str.upper()
        hit = v.str.match(TICKER_RE, na=False).mean()
        # 티커처럼 생긴 값이 80% 이상이고, 값이 거의 안 겹쳐야 함(섹터 컬럼 배제)
        if hit >= 0.8 and v.nunique() >= 0.9 * len(v) and hit > best_hit:
            best, best_hit = c, hit
    return best


def _extract(tables: list[pd.DataFrame], src: str, min_rows: int) -> pd.DataFrame | None:
    """티커처럼 보이는 컬럼 + 충분한 행수를 가진 가장 큰 표를 구성원 목록으로."""
    best = None
    for t in tables:
        if len(t) < min_rows:
            continue
        cols = {_flat(c): c for c in t.columns}
        tcol = _ticker_col(t, cols)
        if tcol is None:
            continue
        scol = _pick(cols, SECTOR_COLS)
        ncol = _pick(cols, NAME_COLS)
        out = pd.DataFrame({
            "ticker": t[tcol].map(_yf_symbol),
            "name": t[ncol] if ncol is not None else t[tcol],
            "sector": t[scol].map(norm_sector) if scol is not None else "Unknown",
        })
        out["src"] = src
        out = out[out["ticker"].astype(str).str.match(r"^[A-Z][A-Z0-9\-]{0,6}$", na=False)]
        if len(out) >= min_rows and (best is None or len(out) > len(best)):
            print(f"    표 채택: {len(out)}행, 컬럼 {list(cols)[:5]}")
            best = out.reset_index(drop=True)
    return best


def fetch_sp500() -> pd.DataFrame | None:
    try:
        d = _extract(_read_tables(SP500_URL), "sp500", 400)
    except Exception as e:
        print(f"  S&P500 조회 실패: {e}")
        return None
    if d is None:
        print("  S&P500 표를 찾지 못함 (위키 레이아웃 변경)")
    return d


def fetch_nasdaq100() -> pd.DataFrame | None:
    try:
        d = _extract(_read_tables(NDX_URL), "ndx100", 50)
    except Exception as e:
        print(f"  NASDAQ-100 조회 실패: {e}")
        return None
    if d is None:
        print("  NASDAQ-100 표를 찾지 못함 (위키 레이아웃 변경)")
    return d


def fetch_market_caps(tickers: list[str], prev: dict[str, float] | None = None,
                      sleep: float = 0.0) -> tuple[dict[str, float], dict[str, str]]:
    """시가총액 + (섹터 미상인 종목용) 섹터를 yfinance 에서 보충."""
    import yfinance as yf
    prev = prev or {}
    caps: dict[str, float] = {}
    secs: dict[str, str] = {}
    for i, t in enumerate(tickers, 1):
        cap = float("nan")
        try:
            tk = yf.Ticker(t)
            fi = tk.fast_info
            v = fi.get("market_cap") if hasattr(fi, "get") else getattr(fi, "market_cap", None)
            if v:
                cap = float(v)
        except Exception:
            pass
        if cap != cap and t in prev:      # NaN
            cap = prev[t]
        caps[t] = cap
        if sleep:
            time.sleep(sleep)
        if i % 50 == 0:
            print(f"  시가총액 {i}/{len(tickers)}", flush=True)
    return caps, secs


def _fill_missing_sectors(uni: pd.DataFrame) -> pd.DataFrame:
    """섹터가 Unknown 인 종목만 yfinance 로 보충 (보통 몇 개 안 됩니다)."""
    miss = uni.index[uni["sector"].eq("Unknown")].tolist()
    if not miss:
        return uni
    import yfinance as yf
    print(f"  섹터 미상 {len(miss)}종목 보충 중...")
    for i in miss:
        t = uni.at[i, "ticker"]
        try:
            s = yf.Ticker(t).info.get("sector")
            if s:
                uni.at[i, "sector"] = norm_sector(s)
        except Exception:
            pass
    return uni


def build(cfg, force: bool = False) -> pd.DataFrame:
    path = cfg.UNIVERSE_CSV
    if not force and os.path.exists(path):
        age = (dt.datetime.now(dt.timezone.utc)
               - dt.datetime.fromtimestamp(os.path.getmtime(path), dt.timezone.utc)).days
        if age <= cfg.UNIVERSE_MAX_AGE_DAYS:
            print(f"유니버스 캐시 사용 ({age}일 전)")
            return pd.read_csv(path)

    frames = []
    if "sp500" in cfg.UNIVERSE_SOURCES:
        d = fetch_sp500()
        if d is not None:
            print(f"  S&P500 {len(d)}종목")
            frames.append(d)
    if "nasdaq100" in cfg.UNIVERSE_SOURCES:
        d = fetch_nasdaq100()
        if d is not None:
            print(f"  NASDAQ-100 {len(d)}종목")
            frames.append(d)

    # 한 소스가 실패해도 나머지로 진행. 전부 실패하면 캐시로 폴백.
    if not frames:
        if os.path.exists(path):
            print("두 소스 모두 실패 — 기존 캐시로 진행합니다")
            return pd.read_csv(path)
        raise RuntimeError("유니버스를 만들 수 없습니다: 위키 조회 실패 + 캐시 없음")

    raw = pd.concat(frames, ignore_index=True)
    srcs = raw.groupby("ticker")["src"].apply(lambda s: "+".join(sorted(set(s))))
    uni = raw.drop_duplicates(subset=["ticker"], keep="first").set_index("ticker")
    uni["src"] = srcs
    uni = uni.reset_index()
    print(f"합집합 {len(raw)}행 → 중복 제거 {len(uni)}종목")

    uni = _fill_missing_sectors(uni)

    prev = {}
    if os.path.exists(path):
        old = pd.read_csv(path)
        if "market_cap" in old.columns:
            prev = dict(zip(old["ticker"], old["market_cap"]))
    print("시가총액 수집 중 (주 1회만 실행됩니다)...")
    caps, _ = fetch_market_caps(uni["ticker"].tolist(), prev)
    uni["market_cap"] = uni["ticker"].map(caps)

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
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import config as cfg  # noqa
    build(cfg, force="--force" in sys.argv)

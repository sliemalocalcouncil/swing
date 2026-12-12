"""
지지선 파라미터 자동 역산.

data/reference/*.csv 의 기존 스캐너 지지선 값에 가장 잘 맞는
(SUPPORT_LOOKBACK, SUPPORT_DEV_MODE, SUPPORT_DEV_K) 조합을 격자 탐색으로 찾아
data/calibration.json 에 캐시합니다. 참조 파일이 바뀌지 않으면 재적합하지 않습니다.

스캔이 이걸 호출하므로 사용자가 따로 할 일은 없습니다.
"""
from __future__ import annotations
import os
import json
import glob
import hashlib
import datetime as dt
import itertools

import numpy as np
import pandas as pd

import indicators as ind

ALIAS = {
    "ticker": ["티커", "ticker", "symbol", "종목코드", "종목"],
    "date":   ["기준일", "발생일", "date", "session", "일자"],
    "close":  ["종가", "close", "현재가"],
    "support":["지지선", "support"],
    "kind":   ["지지선 종류", "지지선종류", "support_kind", "kind"],
    "rsi":    ["RSI", "rsi", "RSI(14)"],
}
GRID_PRICE = ("low", "close")        # 회귀 대상 가격
GRID_LOOKBACK = (20, 25, 30, 40, 50, 60, 75, 90, 120, 150, 200)
GRID_MODE = ("downside", "std")
GRID_K = (0.0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0, 4.0)


def _norm(df: pd.DataFrame) -> pd.DataFrame | None:
    col = {}
    for std, cands in ALIAS.items():
        for c in df.columns:
            if str(c).strip() in cands:
                col[std] = c
                break
    if not {"ticker", "date", "support"} <= set(col):
        return None
    out = df[[col[k] for k in col]].copy()
    out.columns = list(col.keys())
    out["ticker"] = (out["ticker"].astype(str).str.strip().str.upper()
                     .str.replace(".", "-", regex=False))
    out["date"] = pd.to_datetime(out["date"], errors="coerce").dt.normalize()
    for c in ("close", "support", "rsi"):
        if c in out:
            out[c] = pd.to_numeric(out[c], errors="coerce")
    if "kind" not in out:
        out["kind"] = "REGRESSION"
    out["kind"] = out["kind"].astype(str).str.strip().str.upper()
    return out.dropna(subset=["ticker", "date", "support"])


def load_reference(cfg) -> pd.DataFrame:
    files = sorted(glob.glob(os.path.join(cfg.AUTOCAL_DIR, "*.csv")))
    frames = []
    for f in files:
        try:
            d = _norm(pd.read_csv(f, sep=None, engine="python"))
        except Exception as e:
            print(f"  참조 읽기 실패 {os.path.basename(f)}: {e}")
            continue
        if d is not None and len(d):
            d["_src"] = os.path.basename(f)
            frames.append(d)
    if not frames:
        return pd.DataFrame()
    ref = pd.concat(frames, ignore_index=True)
    ref = ref[ref["kind"] == cfg.AUTOCAL_SUPPORT_KIND.upper()]
    return ref.drop_duplicates(subset=["ticker", "date"]).reset_index(drop=True)


def _fingerprint(cfg) -> str:
    h = hashlib.sha256()
    for f in sorted(glob.glob(os.path.join(cfg.AUTOCAL_DIR, "*.csv"))):
        h.update(os.path.basename(f).encode())
        with open(f, "rb") as fh:
            h.update(fh.read())
    h.update(repr((GRID_LOOKBACK, GRID_MODE, GRID_K, cfg.AUTOCAL_SUPPORT_KIND)).encode())
    return h.hexdigest()[:16]


def _fetch(tickers: list[str], start: pd.Timestamp, span_days: int) -> dict[str, pd.DataFrame]:
    import yfinance as yf
    lo = (start - pd.Timedelta(days=span_days + 60)).date()
    out: dict[str, pd.DataFrame] = {}
    for i in range(0, len(tickers), 60):
        b = tickers[i:i + 60]
        try:
            raw = yf.download(b, start=lo, interval="1d", auto_adjust=False,
                              group_by="ticker", threads=True, progress=False)
        except Exception as e:
            print(f"  참조 가격 다운로드 실패: {e}")
            continue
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


def fit(cfg, verbose: bool = True) -> dict | None:
    """격자 탐색으로 최적 파라미터를 찾아 캐시에 저장하고 반환."""
    ref = load_reference(cfg)
    if ref.empty:
        if verbose:
            print(f"캘리브레이션: {cfg.AUTOCAL_DIR} 에 참조 데이터 없음 — 기본값 사용")
        return None

    tickers = sorted(ref["ticker"].unique())
    if verbose:
        print(f"캘리브레이션: 참조 {len(ref)}행 / {len(tickers)}종목 "
              f"({ref['date'].min().date()} ~ {ref['date'].max().date()})")
    px = _fetch(tickers, ref["date"].min(), max(GRID_LOOKBACK))
    if not px:
        if verbose:
            print("  가격 확보 실패 — 기본값 사용")
        return None

    # (티커, 날짜) → 저가 시계열 슬라이스를 미리 잘라 둡니다
    slices: list[tuple[pd.Series, float, str]] = []
    close_mismatch = 0
    for _, r in ref.iterrows():
        d = px.get(r["ticker"])
        if d is None:
            continue
        idx = d.index.normalize()
        pos = int(np.searchsorted(idx.values, r["date"].to_datetime64()))
        if pos >= len(d) or idx[pos] != r["date"]:
            continue
        if pd.notna(r.get("close")) and abs(float(d["Close"].iloc[pos]) / float(r["close"]) - 1) > 0.002:
            close_mismatch += 1
        slices.append((d["Low"].iloc[:pos + 1], d["Close"].iloc[:pos + 1],
                       float(r["support"]), str(r["ticker"])))

    if len(slices) < 4:
        if verbose:
            print(f"  비교 가능 행 {len(slices)}개 — 너무 적어 적합 생략")
        return None
    if close_mismatch and verbose:
        print(f"  주의: 종가 불일치 {close_mismatch}/{len(slices)}건 (분할 미조정 의심)")

    results = []
    for price, lb, mode, k in itertools.product(GRID_PRICE, GRID_LOOKBACK, GRID_MODE, GRID_K):
        errs = []
        for low, close, ref_sup, _ in slices:
            ser = close if price == "close" else low
            if len(ser) < lb:
                continue
            mine = ind.regression_support(ser, lb, mode, k)
            if np.isfinite(mine) and mine > 0:
                errs.append((mine / ref_sup - 1.0) * 100.0)
        if len(errs) < 4:
            continue
        e = np.asarray(errs)
        results.append(dict(price=price, lookback=lb, mode=mode, k=k, n=len(errs),
                            mae=float(np.mean(np.abs(e))), bias=float(np.mean(e)),
                            p90=float(np.percentile(np.abs(e), 90))))
    if not results:
        return None

    results.sort(key=lambda z: z["mae"])
    best = results[0]
    cal = dict(
        fitted_at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        fingerprint=_fingerprint(cfg),
        support_price=best["price"], support_lookback=best["lookback"],
        support_dev_mode=best["mode"], support_dev_k=best["k"],
        n=best["n"], mae=round(best["mae"], 4),
        bias=round(best["bias"], 4), p90=round(best["p90"], 4),
        reliable=bool(best["mae"] <= cfg.AUTOCAL_MAX_MAE),
        runner_up=[{kk: r[kk] for kk in ("price", "lookback", "mode", "k", "mae")}
                   for r in results[1:6]],
        grid_edge=bool(best["k"] in (GRID_K[0], GRID_K[-1])
                       or best["lookback"] in (GRID_LOOKBACK[0], GRID_LOOKBACK[-1])),
    )
    os.makedirs(os.path.dirname(cfg.AUTOCAL_CACHE) or ".", exist_ok=True)
    with open(cfg.AUTOCAL_CACHE, "w", encoding="utf-8") as fh:
        json.dump(cal, fh, ensure_ascii=False, indent=2)

    if verbose:
        print(f"  최적: price={cal['support_price']} lookback={cal['support_lookback']} "
              f"mode={cal['support_dev_mode']} K={cal['support_dev_k']}  "
              f"(MAE {cal['mae']:.2f}% / 편향 {cal['bias']:+.2f}% / n={cal['n']})")
        for r in cal["runner_up"][:3]:
            print(f"    차점: price={r['price']} lb={r['lookback']} {r['mode']} "
                  f"K={r['k']} → MAE {r['mae']:.2f}%")
        if cal.get("grid_edge"):
            print("  주의: 최적값이 탐색 범위 끝에 걸렸습니다 — 실제 최적은 범위 밖일 수 있습니다.")
        if not cal["reliable"]:
            print(f"  경고: MAE {cal['mae']:.2f}% > 기준 {cfg.AUTOCAL_MAX_MAE}% — "
                  f"buffer 기준({cfg.BUFFER_MIN}%)과 자릿수가 비슷합니다.")
            print("        기존 지지선 코드를 indicators.regression_support 로 옮기는 편이 정확합니다.")
    return cal


def apply(cfg, verbose: bool = True) -> dict | None:
    """캐시가 유효하면 그대로, 아니면 재적합한 뒤 cfg 에 반영."""
    if not getattr(cfg, "AUTOCAL_ENABLED", False):
        return None
    cal = None
    if os.path.exists(cfg.AUTOCAL_CACHE):
        try:
            with open(cfg.AUTOCAL_CACHE, encoding="utf-8") as fh:
                cached = json.load(fh)
            if cached.get("fingerprint") == _fingerprint(cfg):
                cal = cached
                if verbose:
                    print(f"캘리브레이션 캐시 사용 (적합 {cached['fitted_at']}, MAE {cached['mae']:.2f}%)")
        except Exception:
            cal = None
    if cal is None:
        cal = fit(cfg, verbose=verbose)
    if cal:
        cfg.SUPPORT_PRICE = str(cal.get("support_price", "low"))
        cfg.SUPPORT_LOOKBACK = int(cal["support_lookback"])
        cfg.SUPPORT_DEV_MODE = str(cal["support_dev_mode"])
        cfg.SUPPORT_DEV_K = float(cal["support_dev_k"])
        if verbose:
            print(f"  적용: PRICE={cfg.SUPPORT_PRICE} LOOKBACK={cfg.SUPPORT_LOOKBACK} "
                  f"MODE={cfg.SUPPORT_DEV_MODE} K={cfg.SUPPORT_DEV_K}")
    return cal


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import config as cfg  # noqa
    fit(cfg)

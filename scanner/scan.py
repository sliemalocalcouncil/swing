"""
메인 스캔. 조건 통과분 → signals.csv + 이메일, 탈락분 → rejected.csv.

조건 (config.py):
  1) 강세 다이버전스 (가격 LL + RSI HL), REQUIRE_STRONG 이면 STRONG 만
  2) buffer = 종가/회귀지지선 - 1  ∈ [BUFFER_MIN, BUFFER_MAX]
  3) RSI ∈ [RSI_MIN, RSI_MAX]
  4) COMPRESSION(볼린저 밴드폭 하위 백분위) 아니어야 함
  5) 쿨다운: 같은 티커 COOLDOWN_DAYS 내 재시그널 금지
"""
from __future__ import annotations
import os
import sys
import argparse
import datetime as dt

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as cfg          # noqa: E402
import indicators as ind      # noqa: E402
import universe as uni_mod    # noqa: E402
import autocal               # noqa: E402

SIGNAL_COLS = [
    "run_date", "session", "ticker", "name", "sector", "src",
    "close", "support", "buffer_pct", "rsi",
    "bb_lower", "bb_mid", "bb_upper", "bb_width", "width_pctl", "compression",
    "div_strong", "div_rsi_gap", "div_sep", "div_p1_date", "div_p2_date",
    "dollar_vol_20d", "market_cap",
]
REJECT_COLS = SIGNAL_COLS + ["reject_reason"]


def download(tickers: list[str], days: int) -> dict[str, pd.DataFrame]:
    import yfinance as yf
    end = dt.date.today() + dt.timedelta(days=1)
    start = end - dt.timedelta(days=days)
    out: dict[str, pd.DataFrame] = {}
    for i in range(0, len(tickers), cfg.DOWNLOAD_BATCH):
        batch = tickers[i:i + cfg.DOWNLOAD_BATCH]
        try:
            raw = yf.download(batch, start=start, end=end, interval="1d",
                              auto_adjust=False, group_by="ticker", threads=True,
                              progress=False, repair=True)
        except Exception as e:
            print(f"  배치 실패 {i}: {e}", flush=True)
            continue
        if raw is None or raw.empty:
            continue
        for t in batch:
            try:
                df = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
            except KeyError:
                continue
            df = df.dropna(subset=["Close", "Low"])
            if len(df) >= cfg.MIN_BARS:
                out[t] = df
        print(f"  다운로드 {min(i + cfg.DOWNLOAD_BATCH, len(tickers))}/{len(tickers)}", flush=True)
    return out


def evaluate(t: str, df: pd.DataFrame, meta: dict) -> dict:
    """한 종목 평가. reject_reason 이 None 이면 BUY."""
    close, low, vol = df["Close"], df["Low"], df["Volume"]
    rsi_s = ind.rsi(close, cfg.RSI_PERIOD)
    bb_lo, bb_mid, bb_up, bb_w = ind.bollinger(close, cfg.BB_PERIOD, cfg.BB_K)
    src_px = close if getattr(cfg, "SUPPORT_PRICE", "low") == "close" else low
    sup = ind.regression_support(src_px, cfg.SUPPORT_LOOKBACK, cfg.SUPPORT_DEV_MODE, cfg.SUPPORT_DEV_K)

    c = float(close.iloc[-1])
    r = float(rsi_s.iloc[-1]) if np.isfinite(rsi_s.iloc[-1]) else float("nan")
    w = float(bb_w.iloc[-1]) if np.isfinite(bb_w.iloc[-1]) else float("nan")
    hist_w = bb_w.dropna().tail(cfg.COMPRESSION_LOOKBACK)
    pctl = float((hist_w <= w).mean() * 100.0) if len(hist_w) >= 30 and np.isfinite(w) else float("nan")
    compression = bool(np.isfinite(pctl) and pctl <= cfg.COMPRESSION_PCTL)
    buf = (c / sup - 1.0) * 100.0 if np.isfinite(sup) and sup > 0 else float("nan")
    dv = ind.dollar_volume(close, vol)
    div = ind.bullish_divergence(low, rsi_s, cfg)

    row = dict(
        ticker=t, name=meta.get("name"), sector=meta.get("sector"), src=meta.get("src"),
        close=round(c, 4), support=round(sup, 4) if np.isfinite(sup) else None,
        buffer_pct=round(buf, 3) if np.isfinite(buf) else None,
        rsi=round(r, 2) if np.isfinite(r) else None,
        bb_lower=round(float(bb_lo.iloc[-1]), 4) if np.isfinite(bb_lo.iloc[-1]) else None,
        bb_mid=round(float(bb_mid.iloc[-1]), 4) if np.isfinite(bb_mid.iloc[-1]) else None,
        bb_upper=round(float(bb_up.iloc[-1]), 4) if np.isfinite(bb_up.iloc[-1]) else None,
        bb_width=round(w, 3) if np.isfinite(w) else None,
        width_pctl=round(pctl, 1) if np.isfinite(pctl) else None,
        compression=compression,
        div_strong=bool(div["strong"]) if div else False,
        div_rsi_gap=round(div["rsi_gap"], 2) if div else None,
        div_sep=div["sep"] if div else None,
        div_p1_date=str(div["p1_date"].date()) if div else None,
        div_p2_date=str(div["p2_date"].date()) if div else None,
        dollar_vol_20d=round(dv, 0) if np.isfinite(dv) else None,
        market_cap=meta.get("market_cap"),
        has_divergence=bool(div),
    )

    # ── 필터 순서대로 평가 ──
    reason = None
    if div is None:
        reason = "no_divergence"
    elif cfg.REQUIRE_STRONG and not div["strong"]:
        reason = f"div_not_strong(gap={div['rsi_gap']:.1f})"
    elif not np.isfinite(buf):
        reason = "support_nan"
    elif buf < cfg.BUFFER_MIN:
        reason = f"buffer_low({buf:.2f}%)"
    elif cfg.BUFFER_MAX is not None and buf > cfg.BUFFER_MAX:
        reason = f"buffer_high({buf:.2f}%)"
    elif not np.isfinite(r):
        reason = "rsi_nan"
    elif r < cfg.RSI_MIN:
        reason = f"rsi_low({r:.1f})"
    elif cfg.RSI_MAX is not None and r > cfg.RSI_MAX:
        reason = f"rsi_high({r:.1f})"
    elif cfg.EXCLUDE_COMPRESSION and compression:
        reason = f"compression(pctl={pctl:.0f})"
    elif cfg.MIN_PRICE and c < cfg.MIN_PRICE:
        reason = f"price_low({c:.2f})"
    elif cfg.MIN_DOLLAR_VOLUME and np.isfinite(dv) and dv < cfg.MIN_DOLLAR_VOLUME:
        reason = f"illiquid({dv/1e6:.1f}M)"
    row["reject_reason"] = reason
    return row


def cooldown_blocked(ticker: str, session: pd.Timestamp) -> bool:
    if not os.path.exists(cfg.SIGNALS_CSV) or cfg.COOLDOWN_DAYS <= 0:
        return False
    try:
        hist = pd.read_csv(cfg.SIGNALS_CSV, usecols=["session", "ticker"])
    except Exception:
        return False
    h = hist[hist["ticker"] == ticker]
    if h.empty:
        return False
    last = pd.to_datetime(h["session"]).max()
    return (session - last).days < cfg.COOLDOWN_DAYS


def append_csv(path: str, rows: list[dict], cols: list[str]) -> None:
    if not rows:
        return
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    df = pd.DataFrame(rows).reindex(columns=cols)
    df.to_csv(path, mode="a", header=not os.path.exists(path), index=False)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="같은 세션 재실행 허용")
    ap.add_argument("--no-email", action="store_true")
    ap.add_argument("--rebuild-universe", action="store_true")
    ap.add_argument("--recalibrate", action="store_true", help="지지선 파라미터 강제 재적합")
    args = ap.parse_args()

    os.makedirs(cfg.DATA_DIR, exist_ok=True)

    # 지지선 파라미터를 기존 스캐너 출력에 맞춰 자동 역산 (data/reference/*.csv)
    if args.recalibrate and os.path.exists(cfg.AUTOCAL_CACHE):
        os.remove(cfg.AUTOCAL_CACHE)
    cal = autocal.apply(cfg)

    uni = uni_mod.build(cfg, force=args.rebuild_universe)
    tickers = uni["ticker"].dropna().astype(str).tolist()
    meta = uni.set_index("ticker").to_dict("index")

    # 최신 거래일 확인 (벤치마크 기준)
    import yfinance as yf
    try:
        bm = yf.download(cfg.BENCHMARK, period="10d", interval="1d",
                         auto_adjust=False, progress=False)
    except Exception as e:
        print(f"벤치마크({cfg.BENCHMARK}) 다운로드 예외 — 중단: {e}"); return 2
    if bm is None or bm.empty:
        print(f"벤치마크({cfg.BENCHMARK}) 데이터 없음 — 중단"); return 2
    session = pd.Timestamp(bm.index[-1]).normalize()
    print(f"최신 거래일: {session.date()}  (티커 {len(tickers)}개)")

    if not args.force and os.path.exists(cfg.RUNLOG_CSV):
        rl = pd.read_csv(cfg.RUNLOG_CSV)
        if (rl["session"].astype(str) == str(session.date())).any():
            print("이 세션은 이미 처리됨 — 종료 (--force 로 재실행)")
            return 0

    print("가격 다운로드...")
    data = download(tickers, cfg.HISTORY_DAYS)
    print(f"유효 종목 {len(data)}개")
    if not data:
        print("\n가격 데이터를 한 종목도 받지 못했습니다 — 스캔 중단.")
        print("yfinance 다운로드가 전부 실패했습니다. 로그 위쪽의 'Failed downloads'")
        print("사유를 확인하십시오(의존성 누락, 네트워크 차단, 티커 형식 등).")
        return 3

    run_date = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    buys, rejects, stale = [], [], 0
    for t, df in data.items():
        if pd.Timestamp(df.index[-1]).normalize() != session:
            stale += 1
            continue
        row = evaluate(t, df, meta.get(t, {}))
        row.update(run_date=run_date, session=str(session.date()))
        if row["reject_reason"] is None:
            if cooldown_blocked(t, session):
                row["reject_reason"] = f"cooldown(<{cfg.COOLDOWN_DAYS}d)"
                rejects.append(row)
            else:
                buys.append(row)
        else:
            if (not cfg.LOG_REJECTED_ONLY_IF_DIVERGENCE) or row["has_divergence"]:
                rejects.append(row)

    buys.sort(key=lambda z: -(z["buffer_pct"] or -99))
    print(f"\nBUY {len(buys)}건 / 탈락기록 {len(rejects)}건 / 최신봉 없음 {stale}건")
    for b in buys:
        print(f"  {b['ticker']:<6} {b['close']:>10.2f}  buffer {b['buffer_pct']:>5.2f}%  "
              f"RSI {b['rsi']:>5.1f}  gap {b['div_rsi_gap']:>4.1f}  {b['sector']}")

    append_csv(cfg.SIGNALS_CSV, buys, SIGNAL_COLS)
    append_csv(cfg.REJECTED_CSV, rejects, REJECT_COLS)
    append_csv(cfg.RUNLOG_CSV, [dict(
        run_date=run_date, session=str(session.date()), universe=len(tickers),
        scanned=len(data) - stale, buys=len(buys), rejects=len(rejects), stale=stale,
        sup_lookback=cfg.SUPPORT_LOOKBACK, sup_mode=cfg.SUPPORT_DEV_MODE,
        sup_k=cfg.SUPPORT_DEV_K, cal_mae=(cal or {}).get("mae"),
    )], ["run_date", "session", "universe", "scanned", "buys", "rejects", "stale",
         "sup_lookback", "sup_mode", "sup_k", "cal_mae"])

    if not args.no_email:
        try:
            import notify
            notify.send(buys, rejects, session, cfg, cal)
        except Exception as e:
            print(f"이메일 실패(스캔 결과는 저장됨): {e}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        import traceback
        print("\n예기치 못한 오류로 중단했습니다. 아래 스택을 그대로 공유하시면 됩니다.\n")
        traceback.print_exc()
        raise SystemExit(1)

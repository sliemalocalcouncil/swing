"""
메인 스캔.

  원본 엔진(engine.compute_signals) → STRONG BULL DIV 신호
        ↓
  필터(config [B]): buffer 2~8%, RSI ≥ 35, COMPRESSION 배제
        ↓
  BUY → signals.csv + 이메일 / 탈락 → rejected.csv

엔진 로직에는 손대지 않습니다. 이 파일은 고르고 기록하고 알리는 일만 합니다.
"""
from __future__ import annotations
import os
import sys
import argparse
import datetime as dt
from time import sleep

import numpy as np
import pandas as pd

if __package__ in (None, ""):   # 직접 실행(python scanner/scan.py) 지원
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "scanner"

from . import config as cfg        # noqa: E402
from . import prices
from . import engine               # noqa: E402
from . import universe as uni_mod  # noqa: E402
from . import notify               # noqa: E402

COLS = ["run_date", "session", "ticker", "name", "sector", "sector_rank",
        "signal_date", "bars_ago", "close", "support", "support_source",
        "buffer_pct", "rsi", "labels", "engine_cooldown", "confluence",
        "atr", "tolerance", "downtrend"]
REJECT_COLS = COLS + ["reject_reason"]


def evaluate(row, ticker, meta, sig_date, bars_ago, session) -> dict:
    close = float(row.Close)
    sup = float(row.master_support)
    buf = (close / sup - 1.0) * 100.0 if np.isfinite(sup) and sup > 0 else float("nan")
    rsi = float(row.RSI)
    labels = str(row.labels)
    rec = dict(
        ticker=ticker, name=meta.get("Name"), sector=meta.get("섹터"),
        sector_rank=meta.get("섹터순위"),
        signal_date=str(sig_date.date()), bars_ago=bars_ago,
        close=round(close, 4), support=round(sup, 4) if np.isfinite(sup) else None,
        support_source=str(row.support_source),
        buffer_pct=round(buf, 3) if np.isfinite(buf) else None,
        rsi=round(rsi, 2), labels=labels,
        engine_cooldown=bool(row.can_label), confluence=int(row.confluence),
        atr=round(float(row.ATR), 4), tolerance=round(float(row.tolerance), 4),
        downtrend=bool(row.downtrend),
        session=str(session.date()),
    )

    reason = None
    if cfg.REQUIRE_ENGINE_COOLDOWN and not bool(row.strong_label):
        reason = "engine_cooldown_blocked"
    elif not np.isfinite(buf):
        reason = "support_nan"
    elif cfg.EXCLUDE_COMPRESSION and "COMPRESSION" in labels:
        reason = "compression"
    elif buf < cfg.BUFFER_MIN:
        reason = f"buffer_low({buf:.2f}%)"
    elif cfg.BUFFER_MAX is not None and buf > cfg.BUFFER_MAX:
        reason = f"buffer_high({buf:.2f}%)"
    elif rsi < cfg.RSI_MIN:
        reason = f"rsi_low({rsi:.1f})"
    elif cfg.RSI_MAX is not None and rsi > cfg.RSI_MAX:
        reason = f"rsi_high({rsi:.1f})"
    rec["reject_reason"] = reason
    return rec


def append_csv(path: str, rows: list[dict], cols: list[str]) -> None:
    if not rows:
        return
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    pd.DataFrame(rows).reindex(columns=cols).to_csv(
        path, mode="a", header=not os.path.exists(path), index=False, encoding="utf-8-sig")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="같은 세션 재실행 허용")
    ap.add_argument("--no-email", action="store_true")
    ap.add_argument("--rebuild-universe", action="store_true")
    ap.add_argument("--lookback", type=int, default=None,
                    help="신호 나이(거래일). 기본은 config.SIGNAL_LOOKBACK_BARS")
    ap.add_argument("--only", default="", help="쉼표로 구분한 티커만 스캔 (테스트)")
    args = ap.parse_args()

    lookback = cfg.SIGNAL_LOOKBACK_BARS if args.lookback is None else args.lookback
    os.makedirs(cfg.DATA_DIR, exist_ok=True)

    session = engine.last_complete_session()
    print(f"확정 일봉: {session.date()} | MODE={cfg.MODE} | 배당조정={cfg.ADJUST_DIVIDENDS} "
          f"| 신호 나이 ≤ {lookback}봉")

    only = [t.strip().upper().replace(".", "-") for t in args.only.split(",") if t.strip()] \
        or [t.strip().upper().replace(".", "-") for t in cfg.ONLY_TICKERS]
    if not only and not args.force and os.path.exists(cfg.RUNLOG_CSV):
        rl = pd.read_csv(cfg.RUNLOG_CSV)
        completed = ((rl["session"].astype(str) == str(session.date()))
                     & (rl["universe"] > 0) & (rl["failed"] <= rl["universe"] * 0.5))
        if completed.any():
            print("이 세션은 이미 처리됨 — 종료 (--force 로 재실행)")
            return 0

    if only:
        tickers, meta = sorted(set(only)), {}
    else:
        uni = uni_mod.build(force=args.rebuild_universe)
        tickers = sorted(uni["Ticker"].dropna().astype(str).unique())
        meta = uni.set_index("Ticker").to_dict("index")

    buys, rejects, failed = [], [], []
    run_date = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    for start in range(0, len(tickers), cfg.BATCH_SIZE):
        batch = tickers[start:start + cfg.BATCH_SIZE]
        for t in batch:
            try:
                df = prices.load(t, session)
                d = engine.compute_signals(df)
                tail = d.tail(lookback + 1).iloc[::-1]
                for offset, (sig_date, row) in enumerate(tail.iterrows()):
                    if not (row.strong_label or row.raw_strong):
                        continue
                    rec = evaluate(row, t, meta.get(t, {}), sig_date, offset, session)
                    rec["run_date"] = run_date
                    (buys if rec["reject_reason"] is None else rejects).append(rec)
            except Exception as e:
                failed.append({"티커": t, "오류": f"{type(e).__name__}: {str(e)[:160]}"})
                if len(failed) <= 5:
                    print(f"{t} 실패: {failed[-1]['오류']}", flush=True)
        print(f"  {min(start + cfg.BATCH_SIZE, len(tickers))}/{len(tickers)} "
              f"| BUY {len(buys)} | 탈락 {len(rejects)} | 실패 {len(failed)}", flush=True)
        sleep(0.3)

    # 같은 티커가 여러 날짜에 신호를 냈으면 가장 최근 1건만 남긴다
    def dedup(recs: list[dict]) -> tuple[list[dict], int]:
        best: dict[str, dict] = {}
        for r in recs:
            cur = best.get(r["ticker"])
            if cur is None or r["bars_ago"] < cur["bars_ago"]:
                best[r["ticker"]] = r
        return list(best.values()), len(recs) - len(best)

    buys, dup_b = dedup(buys)
    rejects, dup_r = dedup(rejects)
    if dup_b or dup_r:
        print(f"중복 제거: BUY {dup_b}건 / 탈락 {dup_r}건 (티커당 최근 신호만 유지)")

    buys.sort(key=lambda z: -(z["buffer_pct"] or -99))
    print(f"\n{'='*72}")
    print(f"BUY {len(buys)}건 / 신호는 떴으나 탈락 {len(rejects)}건 / 실패 {len(failed)}종목")
    if buys:
        print(f"{'티커':<6}{'종가':>10}{'지지선':>10}{'buffer':>9}{'RSI':>7}  {'지지선종류':<11}{'섹터'}")
        for b in buys:
            print(f"{b['ticker']:<6}{b['close']:>10.2f}{b['support']:>10.2f}"
                  f"{b['buffer_pct']:>8.2f}%{b['rsi']:>7.1f}  {b['support_source']:<11}{b['sector']}")
    if rejects:
        from collections import Counter
        cnt = Counter(str(r["reject_reason"]).split("(")[0] for r in rejects)
        print("\n탈락 사유: " + " / ".join(f"{k} {v}건" for k, v in cnt.most_common()))

    allbuf = [r["buffer_pct"] for r in buys + rejects if r.get("buffer_pct") is not None]
    if allbuf:
        a = np.array(allbuf)
        print(f"\n[분포 점검] 신호 {len(a)}건 buffer 중위 {np.median(a):+.2f}% / "
              f"최소 {a.min():+.2f}% / 최대 {a.max():+.2f}%")

    if failed:
        print(f"\n실패 {len(failed)}종목: " +
              ", ".join(f['티커'] for f in failed[:15]) + (" ..." if len(failed) > 15 else ""))
        if len(failed) > len(tickers) * 0.5:
            print("절반 초과 실패했습니다 — 데이터 소스 문제로 보고 중단합니다.")
            return 3

    if not tickers:
        raise RuntimeError("스캔 대상 없음")
    # A ticker-only test must not mark the whole session complete.
    if not only:
        append_csv(cfg.SIGNALS_CSV, buys, COLS)
        append_csv(cfg.REJECTED_CSV, rejects, REJECT_COLS)
        append_csv(cfg.RUNLOG_CSV, [dict(
            run_date=run_date, session=str(session.date()), universe=len(tickers),
            buys=len(buys), rejects=len(rejects), failed=len(failed), lookback=lookback,
        )], ["run_date", "session", "universe", "buys", "rejects", "failed", "lookback"])

    if not args.no_email:
        try:
            notify.send(buys, rejects, session, cfg)
        except Exception as e:
            print(f"이메일 실패(결과는 저장됨): {e}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        import traceback
        print("\n예기치 못한 오류로 중단했습니다. 아래 스택을 공유해 주십시오.\n")
        traceback.print_exc()
        raise SystemExit(1)

"""
쌓인 신호의 실제 성과를 재검증합니다. 필터가 진짜 엣지인지 보는 용도입니다.

진입은 신호 다음 거래일 시가(oc), 참고로 종가 기준(cc)도 같이 냅니다.
백테스트 때 쓴 종가 기준은 실제로 체결할 수 없으므로 oc 가 기준입니다.

  python tools/validate.py              # BUY 만
  python tools/validate.py --rejects    # 탈락분까지 (필터가 버린 게 맞았는지)
"""
from __future__ import annotations
import os, sys, argparse
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from scanner import config as cfg   # noqa
from scanner import engine          # noqa

HOLDS = (3, 5, 10)


def load(path: str) -> pd.DataFrame:
    if not os.path.exists(path):
        return pd.DataFrame()
    d = pd.read_csv(path)
    if d.empty:
        return d
    d["signal_date"] = pd.to_datetime(d["signal_date"])
    return d


def forward(px: pd.DataFrame, date, hold: int) -> tuple[float, float]:
    """(oc, cc) 수익률 %. 데이터 부족이면 NaN."""
    idx = px.index
    pos = idx.searchsorted(date)
    if pos >= len(idx) or idx[pos] != date:
        return np.nan, np.nan
    entry_i, exit_i = pos + 1, pos + 1 + hold
    if exit_i >= len(idx):
        return np.nan, np.nan
    o = float(px["Open"].iloc[entry_i]); c0 = float(px["Close"].iloc[pos])
    cx = float(px["Close"].iloc[exit_i])
    return (cx / o - 1) * 100, (cx / c0 - 1) * 100


def stats(v: np.ndarray) -> str:
    v = v[np.isfinite(v)]
    if len(v) == 0:
        return "표본 없음"
    win = (v > 0).sum()
    g = v[v > 0].sum(); b = -v[v < 0].sum()
    pl = g / b if b > 0 else float("inf")
    return (f"n={len(v):3d}  평균 {v.mean():+6.2f}%  중간 {np.median(v):+6.2f}%  "
            f"승률 {win}/{len(v)} ({win/len(v)*100:.0f}%)  손익비 {pl:.2f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rejects", action="store_true")
    ap.add_argument("--bench", default="QQQ")
    a = ap.parse_args()

    buys = load(cfg.SIGNALS_CSV)
    if buys.empty:
        print(f"{cfg.SIGNALS_CSV} 에 기록이 없습니다. 스캔을 며칠 돌린 뒤 다시 실행하세요.")
        return 0
    rej = load(cfg.REJECTED_CSV) if a.rejects else pd.DataFrame()

    tickers = sorted(set(buys["ticker"]) | (set(rej["ticker"]) if len(rej) else set()))
    print(f"BUY {len(buys)}건 · 탈락 {len(rej)}건 · {len(tickers)}종목 시세 수집\n")
    raw = engine.download(tickers + [a.bench])
    px = {}
    for tk in tickers + [a.bench]:
        try:
            px[tk] = engine.normalize(raw, tk, pd.Timestamp.utcnow().tz_localize(None))
        except Exception:
            pass

    def run(df: pd.DataFrame, label: str):
        print(f"\n{'='*72}\n{label}  (진입: 신호 다음 거래일 시가)")
        for hold in HOLDS:
            oc, cc, ex = [], [], []
            for _, r in df.iterrows():
                p = px.get(r["ticker"])
                if p is None:
                    continue
                a_, c_ = forward(p, r["signal_date"], hold)
                oc.append(a_); cc.append(c_)
                bp = px.get(a.bench)
                if bp is not None and np.isfinite(a_):
                    ba, _ = forward(bp, r["signal_date"], hold)
                    ex.append(a_ - ba if np.isfinite(ba) else np.nan)
            print(f"  {hold:2d}일 보유  {stats(np.array(oc, float))}")
            print(f"            종가기준 참고  {stats(np.array(cc, float))}")
            e = np.array(ex, float)
            if np.isfinite(e).any():
                print(f"            {a.bench} 대비 초과  평균 {np.nanmean(e):+.2f}%p")

    run(buys, f"BUY {len(buys)}건")

    if len(buys) >= 8 and "buffer_pct" in buys:
        med = buys["buffer_pct"].median()
        print(f"\n{'='*72}\nbuffer 중위값 {med:.2f}% 기준 분할 — 상관이 유지되는지 확인")
        for name, sub in (("상위", buys[buys["buffer_pct"] >= med]),
                          ("하위", buys[buys["buffer_pct"] < med])):
            v = []
            for _, r in sub.iterrows():
                p = px.get(r["ticker"])
                if p is not None:
                    v.append(forward(p, r["signal_date"], 5)[0])
            print(f"  {name} ({len(sub)}건, 5일)  {stats(np.array(v, float))}")

    if len(rej):
        for reason in sorted(set(rej["reject_reason"].astype(str).str.split("(").str[0])):
            sub = rej[rej["reject_reason"].astype(str).str.startswith(reason)]
            if len(sub) >= 3:
                run(sub, f"탈락: {reason} ({len(sub)}건) — 평균이 BUY보다 높으면 필터가 틀린 것")

    print(f"\n{'='*72}\n표본 30건 미만이면 어떤 결론도 내지 마세요. "
          "필터 근거가 된 원표본은 16건이었습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

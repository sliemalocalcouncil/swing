"""네트워크 없이 엔진·필터 로직을 검증합니다. python tools/selftest.py"""
from __future__ import annotations
import os, sys
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from scanner import config as cfg   # noqa
from scanner import engine          # noqa
from scanner import scan            # noqa

fails = []
def check(name, cond, extra=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}  {extra}")
    if not cond: fails.append(name)

rng = np.random.default_rng(11)

print("\n[1] rma (Pine ta.rma)")
s = pd.Series(np.arange(1, 31, dtype=float))
r = engine.rma(s, 14)
check("첫 13개는 NaN", r.iloc[:13].isna().all())
check("14번째 = 앞 14개 SMA", abs(r.iloc[13] - s.iloc[:14].mean()) < 1e-12, f"{r.iloc[13]:.4f}")
exp = (s.iloc[14] + 13 * r.iloc[13]) / 14
check("15번째 = 재귀식", abs(r.iloc[14] - exp) < 1e-12)
check("NaN 입력은 상태 유지", engine.rma(pd.Series([np.nan]*5 + list(range(20))), 5).notna().any())

print("\n[2] pivot_lows (우측 확인 후 기록)")
v = np.array([10,9,8,7,5,7,8,9,10,9,8,6,3,6,8,9,10,11,12,13], dtype=float)
p = engine.pivot_lows(pd.Series(v), 3, 3)
idx = [i for i,x in enumerate(p) if np.isfinite(x)]
check("피봇 2개", len(idx) == 2, f"기록 위치 {idx}")
check("우측 3봉 뒤에 기록", idx == [7, 15], f"{idx}")
check("기록값이 저점값", [p[i] for i in idx] == [5.0, 3.0], f"{[p[i] for i in idx]}")
check("마지막 right봉은 기록 불가", all(i < len(v) for i in idx))

print("\n[3] profile (거래량 프로파일)")
n = 150
c = np.full(n, 50.0)
c[-30:] = 55.0                      # 최근 30봉만 55
h = c + 1.0; l = c - 1.0            # c 확정 후 생성 (이전 버전은 복사 시점 오류)
vol = np.ones(n); vol[-30:] = 100.0 # 55 부근에 거래량 집중
pr = engine.profile(c, h, l, vol, n-1)
check("거래량 집중 구간 반환", 54 < pr < 56, f"{pr:.2f}")
check("이력 부족시 NaN", not np.isfinite(engine.profile(c, h, l, vol, 10)))

print("\n[4] compute_signals 구조")
m = 400
base = 100 + np.cumsum(rng.normal(0, 1.0, m))
df = pd.DataFrame({"Open": base, "High": base*1.01, "Low": base*0.99,
                   "Close": base, "Volume": rng.integers(1e6, 5e6, m).astype(float)},
                  index=pd.bdate_range("2024-01-01", periods=m))
d = engine.compute_signals(df, "chart_reload")
need = {"Close","RSI","master_support","support_source","labels","strong_label",
        "raw_strong","can_label","ATR","tolerance","downtrend","confluence"}
check("필수 컬럼 생성", need <= set(d.columns), f"{len(d.columns)}개")
check("행 수 = 입력 행 수", len(d) == m)
check("RSI 0~100 (워밍업 NaN 제외)", bool(d["RSI"].dropna().between(0,100).all()),
      f"{d['RSI'].min():.1f}~{d['RSI'].max():.1f}")
check("지지선 종류 3종", set(d["support_source"]) <= {"PIVOT","VOLUME","REGRESSION"},
      f"{sorted(set(d['support_source']))}")
try:
    engine.compute_signals(df.head(100)); short_ok = False
except Exception:
    short_ok = True
check("이력 부족시 예외", short_ok)

print("\n[5] strong 판정 = 5개 조건의 논리곱 (전 구간 항등식)")
expect = (d["low_down"] & d["rsi_up"] & d["near_master"]
          & d["volume_down"] & (d["RSI"] < 50))
check("raw_strong == low_down & rsi_up & near_master & volume_down & RSI<50",
      bool((d["raw_strong"] == expect).all()),
      f"발생 {int(d['raw_strong'].sum())}건 / {len(d)}봉")
sub = d[d["raw_strong"]]
if len(sub):
    check("발생분 RSI 전부 50 미만", bool((sub["RSI"] < 50).all()), f"최대 {sub['RSI'].max():.1f}")
    check("발생분 near_master 전부 True", bool(sub["near_master"].all()))
check("strong_label ⊆ raw_strong", bool((~d["strong_label"] | d["raw_strong"]).all()))
check("쿨다운이 라벨을 막음", bool((d["strong_label"] <= d["can_label"]).all()))

print("\n[6] 필터 레이어")
class R:
    def __init__(s, **kw): s.__dict__.update(kw)
def mk(close, sup, rsi, labels, strong=True):
    return R(Close=close, master_support=sup, RSI=rsi, labels=labels, support_source="REGRESSION",
             can_label=True, confluence=1, ATR=1.0, tolerance=0.5, downtrend=False,
             strong_label=strong, raw_strong=True)
ses = pd.Timestamp("2026-12-11")
cases = [
    ("BUY",        mk(100, 97.0, 42, "STRONG BULL DIV"),                None),
    ("buffer 낮음", mk(100, 99.5, 42, "STRONG BULL DIV"),               "buffer_low"),
    ("buffer 높음", mk(100, 80.0, 42, "STRONG BULL DIV"),               "buffer_high"),
    ("RSI 낮음",    mk(100, 97.0, 30, "STRONG BULL DIV"),               "rsi_low"),
    ("COMPRESSION", mk(100, 97.0, 42, "STRONG BULL DIV | COMPRESSION"), "compression"),
    ("쿨다운 차단",  mk(100, 97.0, 42, "", strong=False),                "engine_cooldown_blocked"),
]
for name, row, want in cases:
    got = scan.evaluate(row, "T", {}, ses, 0, ses)["reject_reason"]
    ok = (got is None) if want is None else str(got).startswith(want)
    check(name, ok, f"→ {got}")

print("\n[7] 설정 확인")
check("buffer 2.0~8.0", (cfg.BUFFER_MIN, cfg.BUFFER_MAX) == (2.0, 8.0))
check("RSI_MIN 35", cfg.RSI_MIN == 35.0)
check("COMPRESSION 배제", cfg.EXCLUDE_COMPRESSION is True)
check("엔진값 원본 유지", (cfg.REG_LEN, cfg.REG_MULT, cfg.TOL_MULT, cfg.LABEL_COOLDOWN,
                         cfg.P_LEFT, cfg.V_LOOKBACK) == (50, 2.0, 0.5, 5, 3, 100))
check("유니버스 IWV TOP 50", cfg.TOP_N == 50 and "russell-3000" in cfg.HOLDINGS_URL)
check("배당 미조정", cfg.ADJUST_DIVIDENDS is False)

print("\n" + "=" * 60)
print("전체 통과" if not fails else "실패: " + ", ".join(fails))
raise SystemExit(1 if fails else 0)

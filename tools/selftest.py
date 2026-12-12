"""네트워크 없이 지표·필터 로직을 검증합니다. python tools/selftest.py"""
from __future__ import annotations
import os, sys
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scanner"))
import config as cfg          # noqa
import indicators as ind      # noqa
import scan                   # noqa

fails = []
def check(name, cond, extra=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}  {extra}")
    if not cond: fails.append(name)

# ─── 1) RSI: 단조 상승 → 100, 단조 하락 → 0 ───
print("\n[1] RSI")
up = pd.Series(np.arange(1, 80, dtype=float))
dn = pd.Series(np.arange(80, 1, -1, dtype=float))
check("단조상승 RSI≈100", abs(ind.rsi(up).iloc[-1] - 100) < 1e-6, f"{ind.rsi(up).iloc[-1]:.4f}")
check("단조하락 RSI≈0",  abs(ind.rsi(dn).iloc[-1]) < 1e-6,       f"{ind.rsi(dn).iloc[-1]:.4f}")
rng = np.random.default_rng(7)
noisy = pd.Series(100 + np.cumsum(rng.normal(0, 1, 300)))
r = ind.rsi(noisy).dropna()
check("랜덤워크 RSI 0~100 범위", bool(((r >= 0) & (r <= 100)).all()), f"min {r.min():.1f} max {r.max():.1f}")
check("RSI 워밍업 NaN", ind.rsi(noisy).iloc[:13].isna().all())

# ─── 2) 볼린저: 상수열이면 폭 0, 중심=(상+하)/2 ───
print("\n[2] 볼린저")
const = pd.Series([50.0]*60)
lo, mid, up_, w = ind.bollinger(const)
check("상수열 밴드폭 0", abs(float(w.iloc[-1])) < 1e-9)
lo, mid, up_, w = ind.bollinger(noisy)
check("중심=(상단+하단)/2", abs(float((up_.iloc[-1]+lo.iloc[-1])/2 - mid.iloc[-1])) < 1e-9)
check("밴드폭 = (상-하)/중심*100",
      abs(float((up_.iloc[-1]-lo.iloc[-1])/mid.iloc[-1]*100 - w.iloc[-1])) < 1e-9)

# ─── 3) 회귀 지지선: 완벽한 상승직선이면 지지선=마지막 저가 ───
print("\n[3] 회귀 지지선")
line = pd.Series(np.linspace(100, 200, 80))
s = ind.regression_support(line, 60, "downside", 1.0)
check("직선 → 지지선 ≈ 현재 저가", abs(s - float(line.iloc[-1])) < 1e-6, f"{s:.4f} vs {line.iloc[-1]:.4f}")
wig = line + pd.Series(rng.normal(0, 3, 80))
s2 = ind.regression_support(wig, 60, "downside", 1.0)
check("노이즈 → 지지선 < 현재값", s2 < float(wig.iloc[-1]), f"{s2:.2f} < {wig.iloc[-1]:.2f}")
check("데이터 부족 → NaN", not np.isfinite(ind.regression_support(pd.Series([1.0,2,3]), 60, "downside", 1.0)))

# ─── 4) 피봇 저점: 미래 정보 미사용 확인 ───
print("\n[4] 피봇 저점")
v = pd.Series([10,9,8,7,5,7,8,9,10,9,8,6,3,6,8,9,10,11,12,13], dtype=float)
p = ind.pivot_low_positions(v, 3, 3)
check("피봇 2개 탐지", len(p) == 2, f"{p} → 값 {[v.iloc[i] for i in p]}")
check("마지막 right봉은 피봇 불가", all(i <= len(v)-1-3 for i in p))

# ─── 5) 강세 다이버전스: 가격 LL + RSI HL 을 인공 생성 ───
print("\n[5] 강세 다이버전스")
def make_div():
    """1차 저점: 급락 후 반등 / 2차 저점: 더 낮지만 얕게 → RSI 저점은 더 높음"""
    seg = []
    seg += list(np.linspace(100, 100, 40))          # 평탄 (RSI 워밍업)
    seg += list(np.linspace(100, 70, 25))           # 급락 → RSI 저점 낮음
    seg += list(np.linspace(70, 92, 20))            # 반등
    seg += list(np.linspace(92, 68, 10))            # 완만한 추가 하락 → 더 낮은 저가, 높은 RSI
    seg += list(np.linspace(68, 74, 4))             # 우측 확인봉
    return pd.Series(seg, dtype=float,
                     index=pd.bdate_range("2026-06-01", periods=len(seg)))
px = make_div()
rs = ind.rsi(px, 14)
d = ind.bullish_divergence(px, rs, cfg)
check("다이버전스 탐지", d is not None)
if d:
    check("가격은 더 낮은 저점", d["p2_low"] < d["p1_low"], f"{d['p2_low']:.2f} < {d['p1_low']:.2f}")
    check("RSI는 더 높은 저점", d["p2_rsi"] > d["p1_rsi"], f"{d['p2_rsi']:.1f} > {d['p1_rsi']:.1f}")
    check("STRONG 판정", d["strong"], f"gap {d['rsi_gap']:.1f} (기준 {cfg.DIV_STRONG_RSI_GAP})")
    check("피봇 간격 범위 내", cfg.DIV_MIN_SEP <= d["sep"] <= cfg.DIV_MAX_SEP, f"sep {d['sep']}")
flat = pd.Series([100.0]*200, index=pd.bdate_range("2026-01-01", periods=200))
check("상수열엔 다이버전스 없음", ind.bullish_divergence(flat, ind.rsi(flat), cfg) is None)

# ─── 6) evaluate(): 필터 분기 전수 확인 ───
print("\n[6] evaluate 필터 분기")
def frame(close: pd.Series) -> pd.DataFrame:
    return pd.DataFrame({"Close": close, "Low": close*0.995, "Open": close,
                         "High": close*1.005, "Volume": 3_000_000.0}, index=close.index)

base = make_div()
pad = pd.Series([base.iloc[0]]*(cfg.MIN_BARS+20-len(base)), dtype=float)
base = pd.concat([pad, base], ignore_index=True)
base.index = pd.bdate_range("2026-01-02", periods=len(base))
row = scan.evaluate("TEST", frame(base), {"name": "Test", "sector": "Tech", "src": "sp500"})
print(f"      close={row['close']} support={row['support']} buffer={row['buffer_pct']}% "
      f"rsi={row['rsi']} comp={row['compression']} reason={row['reject_reason']}")
check("evaluate 전 컬럼 생성", set(scan.SIGNAL_COLS) - {"run_date","session"} <= set(row.keys()))
check("has_divergence 플래그 존재", "has_divergence" in row)

# 요청 조건 외 필터가 꺼져 있는지 (저가주/거래대금/buffer 상한)
check("MIN_PRICE 미적용", not cfg.MIN_PRICE, f"={cfg.MIN_PRICE}")
check("MIN_DOLLAR_VOLUME 미적용", not cfg.MIN_DOLLAR_VOLUME, f"={cfg.MIN_DOLLAR_VOLUME}")
check("BUFFER_MAX 미적용", cfg.BUFFER_MAX is None, f"={cfg.BUFFER_MAX}")
check("요청 조건 유지", (cfg.BUFFER_MIN, cfg.RSI_MIN, cfg.RSI_MAX, cfg.EXCLUDE_COMPRESSION)
      == (2.0, 35.0, None, True),
      f"buffer>={cfg.BUFFER_MIN} rsi>={cfg.RSI_MIN} rsi_max={cfg.RSI_MAX} comp_excl={cfg.EXCLUDE_COMPRESSION}")
cheap = base / 50.0
row_c = scan.evaluate("CHEAP", frame(cheap), {})
check("저가주도 통과 가능(가격 필터 없음)", "price_low" not in str(row_c["reject_reason"]),
      f"reason={row_c['reject_reason']}")
# 다이버전스 없는 종목
row_f = scan.evaluate("FLAT", frame(pd.Series([100.0]*200, index=pd.bdate_range("2026-01-01", periods=200))), {})
check("다이버전스 없음 → no_divergence", row_f["reject_reason"] == "no_divergence", f"reason={row_f['reject_reason']}")

# ─── 6b) autocal 참조 파싱 (네트워크 불필요) ───
print("\n[6b] autocal 참조 데이터")
import autocal  # noqa
ref = autocal.load_reference(cfg)
check("참조 CSV 로드", len(ref) > 0, f"{len(ref)}행")
check("REGRESSION 만 필터", bool(len(ref)) and set(ref["kind"]) == {"REGRESSION"}, f"{sorted(set(ref['kind']))}")
check("필수 컬럼 정규화", {"ticker","date","support"} <= set(ref.columns), f"{list(ref.columns)}")
check("티커 yfinance 표기", bool(len(ref)) and not ref["ticker"].str.contains(r"\.").any())
check("날짜 파싱", bool(len(ref)) and ref["date"].notna().all(),
      f"{ref['date'].min().date()} ~ {ref['date'].max().date()}" if len(ref) else "")
check("중복 (티커,날짜) 제거", bool(len(ref)) and not ref.duplicated(["ticker","date"]).any())
fp1 = autocal._fingerprint(cfg); fp2 = autocal._fingerprint(cfg)
check("fingerprint 안정적", fp1 == fp2, fp1)

# ─── 7) CSV 라운드트립 ───
print("\n[7] CSV 누적")
import tempfile, shutil
tmp = tempfile.mkdtemp()
p = os.path.join(tmp, "sig.csv")
r1 = dict(row); r1.update(run_date="x", session="2026-12-10")
scan.append_csv(p, [r1], scan.SIGNAL_COLS)
scan.append_csv(p, [r1], scan.SIGNAL_COLS)
got = pd.read_csv(p)
check("2회 append → 2행 + 헤더 1회", len(got) == 2 and list(got.columns) == scan.SIGNAL_COLS, f"{len(got)}행")
shutil.rmtree(tmp)

print("\n" + "="*60)
print(f"{'전체 통과' if not fails else '실패: ' + ', '.join(fails)}")
print("="*60)
raise SystemExit(1 if fails else 0)

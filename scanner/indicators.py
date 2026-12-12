"""지표 계산. 전부 pandas/numpy, 외부 TA 라이브러리 불필요."""
from __future__ import annotations
import numpy as np
import pandas as pd


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Wilder RSI."""
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    a = 1.0 / period
    avg_gain = gain.ewm(alpha=a, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=a, adjust=False, min_periods=period).mean()
    out = pd.Series(np.nan, index=close.index, dtype="float64")
    both = avg_gain.notna() & avg_loss.notna()
    # avg_loss == 0 -> RSI 100 (0/0 은 50 으로 둡니다)
    zero_loss = both & (avg_loss <= 0)
    normal = both & (avg_loss > 0)
    rs = avg_gain[normal] / avg_loss[normal]
    out[normal] = 100.0 - 100.0 / (1.0 + rs)
    out[zero_loss] = np.where(avg_gain[zero_loss] > 0, 100.0, 50.0)
    return out


def bollinger(close: pd.Series, period: int = 20, k: float = 2.0):
    mid = close.rolling(period).mean()
    sd = close.rolling(period).std(ddof=0)
    upper, lower = mid + k * sd, mid - k * sd
    with np.errstate(divide="ignore", invalid="ignore"):
        width = (upper - lower) / mid * 100.0
    return lower, mid, upper, width


def regression_support(low: pd.Series, lookback: int, dev_mode: str, k: float) -> float:
    """저가에 OLS 회귀 → 현재봉 회귀선에서 하방 편차만큼 내린 값을 지지선으로."""
    y = low.to_numpy(dtype="float64")[-lookback:]
    if y.size < max(10, lookback // 3) or not np.isfinite(y).all():
        return float("nan")
    x = np.arange(y.size, dtype="float64")
    slope, intercept = np.polyfit(x, y, 1)
    fit = slope * x + intercept
    resid = y - fit
    if dev_mode == "downside":
        below = resid[resid < 0]
        dev = float(np.sqrt(np.mean(below ** 2))) if below.size else 0.0
    else:
        dev = float(np.std(resid, ddof=0))
    return float(fit[-1] - k * dev)


def pivot_low_positions(low: pd.Series, left: int, right: int) -> list[int]:
    """좌 left / 우 right 봉보다 낮은 지점의 위치 인덱스. 우측 확인이 필요하므로
    마지막 right 봉은 피봇이 될 수 없습니다(미래 정보 사용 방지)."""
    v = low.to_numpy(dtype="float64")
    n = v.size
    out: list[int] = []
    for i in range(left, n - right):
        w = v[i - left: i + right + 1]
        if not np.isfinite(w).all():
            continue
        if v[i] == w.min() and (w.argmin() == left):
            out.append(i)
    return out


def bullish_divergence(low: pd.Series, rsi_s: pd.Series, cfg) -> dict | None:
    """
    최근 두 피봇 저점을 비교해 강세 다이버전스를 판정.
    조건: 가격은 더 낮은 저점(LL), RSI는 더 높은 저점(HL).
    반환: 판정 결과 dict 또는 조건 미달 시 None.
    """
    n = len(low)
    lo_win = low.iloc[-cfg.DIV_LOOKBACK:]
    rs_win = rsi_s.iloc[-cfg.DIV_LOOKBACK:]
    piv = pivot_low_positions(lo_win, cfg.PIVOT_LEFT, cfg.PIVOT_RIGHT)
    if len(piv) < 2:
        return None

    lo_v = lo_win.to_numpy(dtype="float64")
    rs_v = rs_win.to_numpy(dtype="float64")
    w_len = lo_v.size
    p2 = piv[-1]
    # 두 번째 피봇이 최근이어야 함 (윈도 끝에서 DIV_RECENT_BARS + PIVOT_RIGHT 안)
    if (w_len - 1 - p2) > (cfg.DIV_RECENT_BARS + cfg.PIVOT_RIGHT):
        return None

    best = None
    for p1 in reversed(piv[:-1]):
        sep = p2 - p1
        if sep < cfg.DIV_MIN_SEP:
            continue
        if sep > cfg.DIV_MAX_SEP:
            break
        if not (np.isfinite(rs_v[p1]) and np.isfinite(rs_v[p2])):
            continue
        price_ll = lo_v[p2] < lo_v[p1]
        rsi_gap = rs_v[p2] - rs_v[p1]
        if price_ll and rsi_gap >= cfg.DIV_MIN_RSI_GAP:
            best = dict(
                p1_pos=p1, p2_pos=p2, sep=sep,
                p1_low=float(lo_v[p1]), p2_low=float(lo_v[p2]),
                p1_rsi=float(rs_v[p1]), p2_rsi=float(rs_v[p2]),
                rsi_gap=float(rsi_gap),
                strong=bool(rsi_gap >= cfg.DIV_STRONG_RSI_GAP),
            )
            break  # 가장 가까운 유효 피봇 쌍 사용
    if best is None:
        return None
    offset = n - w_len
    best["p1_date"] = low.index[offset + best.pop("p1_pos")]
    best["p2_date"] = low.index[offset + best.pop("p2_pos")]
    return best


def dollar_volume(close: pd.Series, volume: pd.Series, days: int = 20) -> float:
    dv = (close * volume).tail(days)
    return float(dv.mean()) if dv.notna().any() else float("nan")

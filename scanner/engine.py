"""
원본 Colab 노트북(US Sector TOP 50 — STRONG BULL DIV v4.1)의 신호 엔진.
로직은 그대로 옮겼습니다. 수정 금지 — 바꾸면 기존 스캐너와 결과가 달라집니다.

파라미터만 config.py 에서 읽습니다.
"""
from __future__ import annotations
import numpy as np
import pandas as pd

from . import config as cfg
P_LEFT, P_RIGHT = cfg.P_LEFT, cfg.P_RIGHT
V_LOOKBACK, V_SMA_LEN = cfg.V_LOOKBACK, cfg.V_SMA_LEN
REG_LEN, REG_MULT = cfg.REG_LEN, cfg.REG_MULT
ATR_LEN, TOL_MULT, RSI_LEN = cfg.ATR_LEN, cfg.TOL_MULT, cfg.RSI_LEN
LABEL_COOLDOWN = cfg.LABEL_COOLDOWN
CHART_START = cfg.CHART_START


def rma(series, length):
    """Pine ta.rma: 첫 length개 유효 값의 SMA로 초기화."""
    a = np.asarray(series, dtype=float)
    out = np.full(len(a), np.nan)
    seed = []
    state = np.nan
    for i, v in enumerate(a):
        if np.isfinite(v):
            if np.isnan(state):
                seed.append(v)
                if len(seed) == length:
                    state = float(np.mean(seed))
            else:
                state = (v + (length - 1) * state) / length
        out[i] = state
    return pd.Series(out, index=series.index)


def pivot_lows(low, left=P_LEFT, right=P_RIGHT):
    a = np.asarray(low, dtype=float)
    out = np.full(len(a), np.nan)
    for i in range(left, len(a) - right):
        # 동일 저점은 오른쪽(최신) 피벗 우선
        if (a[i] <= a[i - left:i]).all() and (a[i] < a[i + 1:i + right + 1]).all():
            out[i + right] = a[i]
    return out


def profile(c, h, l, v, i):
    if i + 1 < V_LOOKBACK:
        return np.nan
    sl = slice(i - V_LOOKBACK + 1, i + 1)
    lo, hi = l[sl].min(), h[sl].max()
    step = (hi - lo) / 20
    if step <= 0:
        return np.nan
    # Pine과 동일하게 최신 봉부터 합산
    bins = np.zeros(20)
    for j in range(i, i - V_LOOKBACK, -1):
        k = int(np.clip(np.floor((c[j] - lo) / step), 0, 19))
        bins[k] += v[j]
    return lo + step * (int(np.argmax(bins)) + 0.5)


def compute_signals(df, mode=None):
    mode = mode or cfg.MODE
    if mode not in ('chart_reload', 'daily_close'):
        raise ValueError('잘못된 MODE')
    df = df.sort_index().copy()
    if CHART_START:
        df = df.loc[CHART_START:]
    cols = ['Open', 'High', 'Low', 'Close', 'Volume']
    df = df[cols].astype(float).dropna()
    if len(df) < max(REG_LEN, V_LOOKBACK, 200):
        raise ValueError('일봉 이력 부족')
    cs, hs, ls, vs = (df[k] for k in ['Close', 'High', 'Low', 'Volume'])
    c, h, l, v = [s.to_numpy() for s in (cs, hs, ls, vs)]
    n = len(c)
    e50 = cs.ewm(span=50, adjust=False).mean().to_numpy()
    e200 = cs.ewm(span=200, adjust=False).mean().to_numpy()
    down = (e50 < e200) & (c < e50)
    tr = pd.concat([hs - ls, (hs - cs.shift()).abs(), (ls - cs.shift()).abs()], axis=1).max(axis=1)
    atr = rma(tr, ATR_LEN).to_numpy()
    tol = TOL_MULT * atr
    delta = cs.diff()
    up = rma(delta.clip(lower=0), RSI_LEN).to_numpy()
    dn = rma(-delta.clip(upper=0), RSI_LEN).to_numpy()
    with np.errstate(divide='ignore', invalid='ignore'):
        rsi = np.where(dn == 0, 100, np.where(up == 0, 0, 100 - 100 / (1 + up / dn)))
    vsma = vs.rolling(V_SMA_LEN).mean().to_numpy()
    x = np.arange(REG_LEN, dtype=float)
    xd = x - x.mean()
    weights = 1 / REG_LEN + xd * xd[-1] / np.dot(xd, xd)
    mid = np.full(n, np.nan)
    mid[REG_LEN - 1:] = np.convolve(c, weights[::-1], mode='valid')
    reg = mid - REG_MULT * cs.rolling(REG_LEN).std(ddof=0).to_numpy()
    piv = pivot_lows(l)
    buf = []
    vol_support = np.nan
    previous_master = np.nan
    last_label = 0  # Pine var int last_label_bar = 0
    records = []
    for i in range(n):
        if down[i] and np.isfinite(piv[i]):
            buf.append(piv[i])
            buf = buf[-10:]
        ps = np.nan
        if len(buf) > 1:
            for pv in buf:
                if sum(abs(pv - other) <= tol[i] for other in buf) >= 2:
                    ps = pv
                    break
        if down[i] and (mode == 'daily_close' or i == n - 1):
            new_vol = profile(c, h, l, v, i)
            if np.isfinite(new_vol):
                vol_support = new_vol
        near_p = abs(c[i] - ps) <= tol[i]
        near_v = abs(c[i] - vol_support) <= tol[i]
        near_r = abs(c[i] - reg[i]) <= tol[i]
        ms = ps if near_p else vol_support if near_v else reg[i]
        source = 'PIVOT' if near_p else 'VOLUME' if near_v else 'REGRESSION'
        low_down = i > 0 and l[i] < l[i - 1]
        rsi_up = i > 0 and rsi[i] > rsi[i - 1]
        volume_down = i > 0 and v[i] < v[i - 1]
        near_master = abs(c[i] - ms) <= 2 * tol[i]
        bull = low_down and rsi_up and near_master
        strong = bull and volume_down and rsi[i] < 50
        breakdown = i > 0 and c[i] < ms and c[i - 1] >= previous_master and v[i] > vsma[i]
        capitulation = down[i] and v[i] > 2.5 * vsma[i] and rsi[i] < 25 and c[i] <= ms
        reversal = (i >= 3 and c[i] > e50[i] and c[i - 1] <= e50[i - 1]
                    and e50[i] > e50[i - 3] and c[i] > ms and v[i] > vsma[i])
        compression = abs(c[i] - ms) <= tol[i] and h[i] - l[i] < atr[i] and v[i] < vsma[i]
        can_label = i - last_label > LABEL_COOLDOWN
        flags = {'STRONG BULL DIV': strong, 'CAPITULATION': capitulation,
                 'BREAKDOWN': breakdown, 'TREND REVERSAL': reversal, 'COMPRESSION': compression}
        labels = [name for name, flag in flags.items() if flag and can_label]
        if labels:
            last_label = i
        records.append(dict(Close=c[i], Low=l[i], Volume=v[i], EMA50=e50[i], EMA200=e200[i],
            RSI=rsi[i], ATR=atr[i], tolerance=tol[i], downtrend=down[i],
            pivot_confirmed=piv[i], pivot_support=ps, vol_support=vol_support,
            reg_support=reg[i], master_support=ms, support_source=source,
            confluence=int(near_p) + int(near_v) + int(near_r),
            low_down=low_down, rsi_up=rsi_up, volume_down=volume_down,
            rsi_below_50=rsi[i] < 50, near_master=near_master, raw_strong=strong,
            can_label=can_label, strong_label='STRONG BULL DIV' in labels,
            labels=' | '.join(labels), last_label_bar=last_label))
        previous_master = ms
    return pd.DataFrame(records, index=df.index)


def last_complete_session():
    import pandas_market_calendars as mcal
    now = pd.Timestamp.now(tz='UTC')
    day = now.tz_convert('America/New_York').date()
    schedule = mcal.get_calendar('NYSE').schedule(
        start_date=day - pd.Timedelta(days=14), end_date=day)
    ready = schedule[schedule.market_close + pd.Timedelta(minutes=cfg.CLOSE_BUFFER_MIN) <= now]
    if ready.empty:
        raise RuntimeError('확정 거래일 확인 불가')
    return pd.Timestamp(ready.index[-1]).normalize()


def normalize(raw, ticker, asof):
    if isinstance(raw.columns, pd.MultiIndex):
        for level in range(raw.columns.nlevels):
            if ticker in raw.columns.get_level_values(level):
                raw = raw.xs(ticker, axis=1, level=level)
                break
    df = raw[['Open', 'High', 'Low', 'Close', 'Volume']].copy().dropna()
    idx = pd.DatetimeIndex(df.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    df.index = idx.normalize()
    df = df[~df.index.duplicated(keep='last')].sort_index().loc[:asof]
    if df.empty or df.index[-1] != asof:
        raise ValueError('최신 확정 일봉 누락 또는 시세 지연')
    return df


def download(tickers):
    import yfinance as yf
    return yf.download(tickers, period=cfg.DOWNLOAD_PERIOD, interval='1d',
                       auto_adjust=cfg.ADJUST_DIVIDENDS, prepost=False, progress=False,
                       threads=True, group_by='ticker')

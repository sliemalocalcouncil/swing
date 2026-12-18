"""Load daily bars without substituting stale or extended-hours prices."""
from functools import lru_cache
from time import sleep

import pandas as pd
import pandas_market_calendars as mcal
import yfinance as yf

from . import config as cfg, engine


@lru_cache(maxsize=8)
def market_close(session):
    return mcal.get_calendar("NYSE").schedule(session, session).market_close.iloc[0]


def recover_close(data, ticker, session, meta):
    close = market_close(session)
    stamp = meta.get("regularMarketTime")
    price = meta.get("regularMarketPrice")
    if meta.get("symbol") != ticker or stamp is None or price is None:
        return
    when = (pd.Timestamp(stamp, unit="s", tz="UTC")
            if isinstance(stamp, (int, float)) else pd.Timestamp(stamp))
    row = data.loc[session]
    if (when.tzinfo is not None and close <= when <= close + pd.Timedelta(minutes=5)
            and row.Volume > 0 and float(price) > 0
            and row.Low - 0.0001 <= float(price) <= row.High + 0.0001):
        data.at[session, "Close"] = float(price)
        print(f"{ticker} {session.date()} 종가 복구 {price} ({when})")


def history(ticker, session):
    stock = yf.Ticker(ticker)
    data = stock.history(period=cfg.DOWNLOAD_PERIOD, interval="1d",
                         auto_adjust=cfg.ADJUST_DIVIDENDS, actions=False,
                         prepost=False, timeout=20)
    if data.empty:
        raise ValueError("일봉 응답 없음")
    data.index = data.index.tz_localize(None).normalize()
    data = data.loc[~data.index.duplicated(keep="last")].copy()
    if (not cfg.ADJUST_DIVIDENDS and session in data.index
            and pd.isna(data.at[session, "Close"])):
        recover_close(data, ticker, session, stock.history_metadata)
    return engine.normalize(data, ticker, session)


def load(ticker, session):
    for attempt in range(3):
        try:
            return history(ticker, session)
        except yf.exceptions.YFRateLimitError:
            if attempt == 2:
                raise
            delay = 30 * (attempt + 1)
            print(f"{ticker} Yahoo 요청 제한, {delay}초 후 재시도", flush=True)
            sleep(delay)
        except (ValueError, TimeoutError):
            if attempt:
                raise
            sleep(1)

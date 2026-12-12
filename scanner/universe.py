"""유니버스: IWV(러셀3000 ETF) 보유종목 → 섹터별 보유 시장가치 상위 N.

원본 노트북 parse_holdings / get_sector_tickers 를 그대로 옮겼습니다.
다만 자동 실행용이라, 조회 실패 시 예외로 죽지 않고 캐시로 폴백합니다.
"""
from __future__ import annotations
import csv
import io
import os
import datetime as dt

import pandas as pd

from . import config as cfg
UNIVERSE = pd.DataFrame()


def parse_holdings(text):
    lines = text.lstrip('﻿').splitlines()
    header = next((i for i, l in enumerate(lines)
                   if l.startswith('Ticker,') or l.startswith('"Ticker",')), None)
    if header is None:
        raise ValueError('보유종목 CSV 헤더 누락')
    asof = next((row[1] for row in csv.reader(lines[:header])
                 if len(row) > 1 and 'Fund Holdings as of' in row[0]), '미확인')
    df = pd.read_csv(io.StringIO('\n'.join(lines[header:])), dtype=str)
    df.columns = df.columns.str.strip()
    required = ['Ticker', 'Name', 'Sector', 'Asset Class', 'Market Value', 'Location', 'Exchange']
    if not set(required).issubset(df.columns):
        raise ValueError('보유종목 필수 열 누락')
    df = df[df['Asset Class'].str.strip().eq('Equity')
            & df['Location'].str.strip().eq('United States')].copy()
    df['Sector'] = df['Sector'].replace({'Communication Services': 'Communication',
                                         'Healthcare': 'Health Care'})
    df['Ticker'] = df['Ticker'].str.strip().str.upper().str.replace('.', '-', regex=False)
    df['Market Value'] = pd.to_numeric(
        df['Market Value'].str.replace(r'[^0-9.\-]', '', regex=True), errors='coerce')
    df = df[df['Ticker'].str.fullmatch(r'[A-Z][A-Z0-9-]{0,9}', na=False) & df['Market Value'].gt(0)]
    df = df[df['Sector'].isin(cfg.SECTORS)]
    if df.empty:
        raise ValueError('유효한 미국 주식 보유종목 없음')
    df = df.sort_values('Market Value', ascending=False).drop_duplicates('Ticker')
    df['섹터순위'] = df.groupby('Sector').cumcount() + 1
    df['섹터'] = df['Sector'].map(cfg.SECTORS)
    return df, asof


def build(force: bool = False) -> pd.DataFrame:
    """IWV 보유종목으로 유니버스 구성. 실패하면 캐시 사용."""
    global UNIVERSE
    import requests
    path = cfg.UNIVERSE_CSV
    try:
        r = requests.get(cfg.HOLDINGS_URL, headers={'User-Agent': 'Mozilla/5.0'}, timeout=45)
        r.raise_for_status()
        df, asof = parse_holdings(r.content.decode('utf-8-sig'))
        selected = cfg.SELECT_SECTORS or list(cfg.SECTORS)
        invalid = set(selected) - set(cfg.SECTORS)
        if invalid:
            raise ValueError(f'알 수 없는 섹터: {invalid}')
        uni = df[df['Sector'].isin(selected) & df['섹터순위'].le(cfg.TOP_N)].copy()
        if uni.empty:
            raise ValueError('선정된 종목 없음')
        print(f'IWV 보유종목 기준일: {asof} | 유효 주식: {len(df)} | 선정: {len(uni)}')
        print('순위 기준: ETF 보유 시장가치 (유동시가총액 대용치)')
        print(uni.groupby('섹터').size()
              .reindex([cfg.SECTORS[x] for x in selected], fill_value=0).to_string())
        uni['built_at'] = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d')
        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
        uni.to_csv(path, index=False, encoding='utf-8-sig')
        UNIVERSE = uni
        return uni
    except Exception as e:
        print(f'IWV 보유종목 조회 실패: {e}')
        if os.path.exists(path):
            print('  → 기존 캐시로 진행합니다')
            UNIVERSE = pd.read_csv(path)
            return UNIVERSE
        raise RuntimeError('유니버스를 만들 수 없습니다: 조회 실패 + 캐시 없음')

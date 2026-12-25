"""데이터 공급자와 통일된 신선도·완성 봉 검사.

모든 공급자는 같은 형태의 일봉 DataFrame을 반환한다:
  index=날짜(DatetimeIndex, 오름차순), columns=Open/High/Low/Close/Volume
검사(validate_daily)는 공급자와 무관하게 동일하게 적용된다.
미국장 시간 기준은 America/New_York(ET)이며 서머타임은 zoneinfo가 처리한다.
"""
from __future__ import annotations
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pandas as pd

ET = ZoneInfo("America/New_York")
COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


class DataQualityError(Exception):
    pass


def validate_daily(df: pd.DataFrame, cfg, now: datetime | None = None) -> pd.DataFrame:
    """완성 봉만 남기고 신선도를 검사한다. 기준 미달이면 DataQualityError."""
    now = now or datetime.now(ET)
    if df is None or df.empty:
        raise DataQualityError("데이터 없음")
    df = df.copy()
    idx = pd.to_datetime(df.index)
    if idx.tz is not None:
        idx = idx.tz_convert(ET).tz_localize(None)
    df.index = idx.normalize()
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.dropna(subset=COLUMNS)                      # 미완성/결측 봉 제거
    df = df[(df["Close"] > 0) & (df["Volume"] >= 0)]
    # 장중(마감 16:00 ET + 버퍼 전)에는 당일 봉을 미완성으로 보고 제외
    today = now.date()
    close_ready = now.replace(hour=16, minute=0, second=0, microsecond=0) \
        + timedelta(minutes=cfg.market_close_buffer_min)
    if len(df) and df.index[-1].date() == today and now < close_ready:
        df = df.iloc[:-1]
    if len(df) < cfg.min_daily_bars:
        raise DataQualityError(f"일봉 부족: {len(df)} < {cfg.min_daily_bars}")
    last = df.index[-1].date()
    if last > today:
        raise DataQualityError(f"미래 날짜 봉: {last}")
    if (today - last).days > cfg.max_stale_calendar_days:
        raise DataQualityError(f"데이터 오래됨: 마지막 봉 {last}, 오늘(ET) {today}")
    return df


def resample_completed(daily: pd.DataFrame, rule: str) -> pd.DataFrame:
    """주봉(W-FRI)/월봉(ME) 리샘플링. 기간이 끝나지 않은 마지막 봉은 제외한다."""
    agg = {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
    out = daily.resample(rule).agg(agg).dropna(subset=COLUMNS)
    if len(out) and out.index[-1].date() > daily.index[-1].date():
        out = out.iloc[:-1]   # 아직 끝나지 않은 주/월
    return out


# ---------------------------------------------------------------- yfinance
def yahoo_symbol(code: str) -> str:
    """BRK.B, BF.B 같은 클래스주는 야후에서 BRK-B 형태로 쓴다."""
    return code.replace(".", "-")


def fetch_yfinance(tickers: list[dict], period: str = "5y",
                   chunk: int = 100) -> dict[str, pd.DataFrame]:
    """tickers: [{'code':'AAPL'}, ...] -> {code: 일봉}. 100종목씩 나눠 받는다."""
    import yfinance as yf
    symbols = {t["code"]: yahoo_symbol(t["code"]) for t in tickers}
    codes = list(symbols)
    result: dict[str, pd.DataFrame] = {}
    for i in range(0, len(codes), chunk):
        batch = codes[i:i + chunk]
        raw = yf.download([symbols[c] for c in batch], period=period, auto_adjust=True,
                          group_by="ticker", progress=False, threads=True)
        for code in batch:
            try:
                sub = raw[symbols[code]][COLUMNS] if len(batch) > 1 else raw[COLUMNS]
            except Exception:
                continue
            if sub.dropna(how="all").empty:
                continue
            result[code] = sub
    return result


# ---------------------------------------------------------------- CSV (테스트/백테스트용)
def fetch_csv(path: str) -> pd.DataFrame:
    df = pd.read_csv(path, parse_dates=["date"], index_col="date")
    return df[COLUMNS]


# ---------------------------------------------------------------- Massive (구 Polygon.io)
def fetch_massive(tickers: list[dict], cache_path: str = "data/massive_cache.json",
                  years: int = 2, min_interval_sec: float = 13.0) -> dict[str, pd.DataFrame]:
    """Massive grouped daily bars로 전 종목 일봉을 날짜 단위로 수집한다.

    무료 플랜(분당 5회, 2년치) 기준 설계:
    - 날짜당 1회 호출로 전 종목을 받으므로 종목별 호출(518회)보다 훨씬 적다.
    - 받은 날짜는 캐시 파일에 저장하고, 다음 실행에서는 빠진 날짜만 받는다.
      처음 한 번은 약 500거래일치라 오래 걸리지만 이후에는 하루 1회면 된다.
    - 키는 환경변수 MASSIVE_API_KEY에서만 읽는다.
    - 조정주가(adjusted=true) 캐시는 분할·배당 뒤 과거 가격이 달라질 수 있어
      한 달에 한 번쯤 캐시 파일을 지우고 다시 받는 것을 권한다.
    """
    import json
    import os
    import time
    from pathlib import Path

    import requests

    api_key = os.getenv("MASSIVE_API_KEY", "").strip()
    if not api_key:
        raise DataQualityError(
            "Massive API 키가 없습니다. 환경변수 MASSIVE_API_KEY를 설정하세요. "
            "(코드에 키를 직접 적지 마세요)")
    wanted = {t["code"] for t in tickers}
    cache_file = Path(cache_path)
    cache: dict = {}
    if cache_file.exists():
        try:
            cache = json.loads(cache_file.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            cache = {}

    today = datetime.now(ET).date()
    start = today - timedelta(days=365 * years)
    days = [d.date() for d in pd.bdate_range(start, today)]
    missing = [d for d in days if d.isoformat() not in cache]
    if missing:
        print(f"Massive: 캐시에 없는 {len(missing)}일치 수집 시작 "
              f"(무료 플랜 분당 5회 기준 약 {len(missing) * min_interval_sec / 60:.0f}분)")
    last_call = 0.0
    for i, day in enumerate(missing):
        wait = min_interval_sec - (time.monotonic() - last_call)
        if wait > 0:
            time.sleep(wait)
        url = (f"https://api.massive.com/v2/aggs/grouped/locale/us/market/stocks/"
               f"{day.isoformat()}")
        skipped = False
        for attempt in range(3):
            last_call = time.monotonic()
            r = requests.get(url, timeout=30,
                             params={"adjusted": "true", "apiKey": api_key})
            if r.status_code == 429:  # rate limit: 1분 쉬고 재시도
                time.sleep(60)
                continue
            if r.status_code in (403, 404):
                # 아직 공개되지 않은 최근 거래일(무료 플랜 지연 등)은
                # 전체 스캔을 죽이지 말고 건너뛴다. 캐시에 빈 값으로
                # 기록하지 않아 다음 실행에서 다시 시도한다.
                print(f"Massive: {day.isoformat()} 데이터 미공개"
                      f"({r.status_code}) — 건너뛰고 기존 데이터로 스캔")
                skipped = True
                break
            r.raise_for_status()
            break
        if skipped:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(cache), encoding="utf-8")
            continue
        rows = {}
        for bar in r.json().get("results", []) or []:
            code = bar.get("T")
            if code in wanted:
                rows[code] = [bar.get("o"), bar.get("h"), bar.get("l"),
                              bar.get("c"), bar.get("v")]
        cache[day.isoformat()] = rows  # 휴장일은 빈 dict로 기록해 재호출 방지
        if (i + 1) % 20 == 0 or i + 1 == len(missing):
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(cache), encoding="utf-8")
            print(f"Massive: {i + 1}/{len(missing)}일 수집·캐시 저장")

    per_code: dict[str, list] = {c: [] for c in wanted}
    for day_str in sorted(cache):
        for code, vals in cache[day_str].items():
            if code in per_code and vals and vals[3] is not None:
                per_code[code].append((day_str, *vals))
    result = {}
    for code, rows in per_code.items():
        if not rows:
            continue
        df = pd.DataFrame(rows, columns=["date", *COLUMNS]).set_index("date")
        df.index = pd.to_datetime(df.index)
        result[code] = df.astype(float)
    return result

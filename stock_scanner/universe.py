"""유니버스: S&P500 + 나스닥100 실제 구성종목.

- S&P500: Wikipedia 'List of S&P 500 companies' 구성종목 표 (약 503종목)
- 나스닥100: Wikipedia 'List of NASDAQ-100 companies' 구성종목 표 (약 101종목)
- 두 지수에 겹치는 종목은 한 번만 넣고 market에 'SP500+NASDAQ100'으로 표시한다.
- Wikipedia는 공식 지수 발표처가 아니므로, 표가 바뀌면 구성도 바뀐다.
  종목 수 검사를 통과하지 못하면 실패로 처리한다(조용한 축소 금지).
- 성공 시 universe_cache.csv에 저장해 두고, 다음 실행에서 수집이 실패하면
  캐시를 쓴다(캐시 사용 사실은 결과물에 명시). universe.csv를 직접 준비해도 된다.
"""
from __future__ import annotations
import csv
import io
import os

SP500_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
NASDAQ100_URL = "https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies"
HEADERS = {"User-Agent": "Mozilla/5.0 (stock-scanner-us; universe fetch)"}
ROOT = os.path.join(os.path.dirname(__file__), "..")


def load_universe(csv_path: str | None = None) -> tuple[list[dict], str]:
    """(종목 목록, 유니버스 출처 설명) 반환. 종목: {code, name, market}"""
    try:
        items, note = _from_wikipedia()
        _save_cache(items)
        return items, note
    except Exception as e:
        for path, label in ((csv_path, "universe.csv 파일"),
                            (os.path.join(ROOT, "universe.csv"), "universe.csv 파일"),
                            (os.path.join(ROOT, "universe_cache.csv"), "universe_cache.csv 캐시")):
            if path and os.path.exists(path):
                return _from_csv(path), f"{label} (Wikipedia 수집 실패: {e})"
        raise RuntimeError(
            f"유니버스를 가져오지 못했습니다 (Wikipedia: {e}). "
            "네트워크를 확인하거나 universe.csv를 준비하세요."
        ) from e


def _fetch_table(url: str, ticker_col: str, name_col: str):
    import pandas as pd
    import requests
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    for table in pd.read_html(io.StringIO(r.text)):
        if ticker_col in table.columns and name_col in table.columns:
            return table
    raise RuntimeError(f"구성종목 표를 찾지 못함: {url}")


def _from_wikipedia() -> tuple[list[dict], str]:
    sp = _fetch_table(SP500_URL, "Symbol", "Security")
    nq = _fetch_table(NASDAQ100_URL, "Ticker", "Company")
    if len(sp) < 450 or len(nq) < 90:
        raise RuntimeError(f"구성종목 수 이상: S&P500={len(sp)}, 나스닥100={len(nq)}")

    merged: dict[str, dict] = {}
    for _, r in sp.iterrows():
        code = str(r["Symbol"]).strip().upper()
        merged[code] = {"code": code, "name": str(r["Security"]).strip(), "market": "SP500"}
    overlap = 0
    for _, r in nq.iterrows():
        code = str(r["Ticker"]).strip().upper()
        if code in merged:
            merged[code]["market"] = "SP500+NASDAQ100"
            overlap += 1
        else:
            merged[code] = {"code": code, "name": str(r["Company"]).strip(),
                            "market": "NASDAQ100"}
    items = [merged[c] for c in sorted(merged)]
    note = (f"S&P500 실제 구성종목 {len(sp)}개 + 나스닥100 실제 구성종목 {len(nq)}개 "
            f"(중복 {overlap}개 제거, 합계 {len(items)}종목, Wikipedia 구성종목 표 기준)")
    return items, note


def _save_cache(items: list[dict]) -> None:
    try:
        with open(os.path.join(ROOT, "universe_cache.csv"), "w", newline="",
                  encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["code", "name", "market"])
            w.writeheader()
            w.writerows(items)
    except OSError:
        pass  # 캐시 저장 실패는 스캔을 막지 않는다


def _from_csv(path: str) -> list[dict]:
    with open(path, encoding="utf-8-sig") as f:
        return [{"code": r["code"].strip().upper(), "name": r.get("name", "").strip(),
                 "market": r["market"].strip().upper()} for r in csv.DictReader(f)]

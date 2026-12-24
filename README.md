# 미국 주식 스캐너 (신규)

S&P500 + 나스닥100 종목에서 **바닥권 전환 패턴**을 찾는 스캐너다.
한국판(`stock-scanner-kr`)과 같은 구조이며, L2KDJ가 바닥에서 먼저 출발하고
MACD가 확인해 주는 순서를 1·2·3단계로 나누고, 분류된 **전 종목**을 오래
추적해 패턴 성적표를 만드는 것이 목적이다. Top 5만 추적하지 않는다.

## 유니버스 (정확히 무엇인가)

| 구분 | 방법 | 실제 구성종목인가 |
|---|---|---|
| S&P500 | Wikipedia 'List of S&P 500 companies' 구성종목 표 (약 503종목) | 예 |
| 나스닥100 | Wikipedia 'List of NASDAQ-100 companies' 구성종목 표 (약 101종목) | 예 |

- 두 지수에 겹치는 종목은 한 번만 넣고 `market`에 `SP500+NASDAQ100`으로 표시한다.
- Wikipedia는 공식 지수 발표처가 아니므로 표가 바뀌면 구성도 바뀐다.
  종목 수가 기준(S&P500 450, 나스닥100 90) 미만이면 실패로 처리한다.
- 수집 성공 시 `universe_cache.csv`에 저장하고, 다음 실행에서 수집이 실패하면
  캐시를 쓴다(사용 사실은 결과물에 명시). `universe.csv`(code,name,market)를
  직접 준비해도 된다.
- 클래스주(BRK.B, BF.B)는 야후 심볼(BRK-B, BF-B)로 변환해 조회한다.

## 지표 (일·주·월봉)

- **L2KDJ**: RSV(9일) → K·D를 각각 2겹 평활(EMA alpha=1/3), J=3K-2D.
  표준 KDJ보다 노이즈가 적고 신호가 조금 늦다. (기존 Pine 로직과 다를 수 있음)
- **MACD** 12·26·9, **RSI** 14(Wilder), **OBV** + 20일 신호선, CMF(20, 수급 추정)
- 신호 상태: `B`(바닥권 골든크로스) / `GC` / `IM`(임박) / `UP` / `DN`

## 바닥권 단계와 점수

- **1단계 바닥포착**: 신호가 아직 안 터진 바닥 매집 구간
- **2단계 KDJ출발**: L2KDJ 출발, MACD는 아직 0선 아래/임박
- **3단계 MACD확인**: MACD가 0선 아래에서 B/GC
- **above0**: 이미 0선 위 추세 (바닥 후보와 섞지 않음)

점수는 경험적 가중합(멀티 타임프레임 신호 + 저점 깊이 + 거래량/CMF 추정
- 과열·RSI 과매수 감점)이며, **패턴 성적표로 검증되기 전에는 추천 근거가
아니라 정렬 기준**이다. CMF·거래량비는 실제 기관/고래 매매가 아니다.

## 데이터 품질 (통일 기준, 조용한 실패 금지)

모든 공급자·타임프레임에 같은 검사를 적용한다. 시간 기준은
America/New_York(ET)이며 서머타임은 자동 처리된다.

- 미완성 봉 제외: 결측 봉, 장중(16:00 ET + 30분 전) 당일 봉, 끝나지 않은 주/월봉
- 신선도: 마지막 완성 봉이 5일(달력)보다 오래되면 그 종목 실패
- 성공률: 수집 성공 종목이 85% 미만이면 **보고서 없이 종료 코드 2**로 실패
- 조정주가: yfinance `auto_adjust=True`로 통일, 100종목씩 나눠 다운로드

## 실행

```bash
pip install -r requirements.txt
python scanner_us.py scan                 # yfinance, 전 종목
python scanner_us.py scan --provider massive  # Massive(구 Polygon.io) 무료 플랜
python scanner_us.py scan --limit 20      # 테스트
python scanner_us.py pattern-report       # 패턴 성적표 (표본 쌓인 뒤)
python -m unittest discover tests         # 단위 테스트
```

결과: `output/US_Scanner_YYYY-MM-DD.xlsx`(요약·전체·단계별 시트),
추적 DB `data/tracking.db`(scans/signals/outcomes 테이블).

미국장 마감 뒤 한국 시간으로는 다음 날 새벽~아침에 돌리는 것이 맞다.
장중에 돌리면 당일 봉은 미완성으로 제외되고 전일 확정 봉 기준으로 계산된다.

## 패턴 추적 흐름

1. 매일 `scan` → 분류된 전 종목 신호 스냅샷이 `signals`에 저장됨
2. 시간이 지나면 `tracking.update_outcomes()`로 5/10/20거래일 성과 기록
   (MFE/MAE 포함). 이 호출을 정기 작업에 붙이는 것은 다음 단계다.
3. `pattern-report` → 단계별·점수구간별 승률/평균수익/MFE/MAE.
   표본 5개 미만은 "표본 부족"으로 표시된다.

## 파일 구조

```
scanner_us.py               실행 진입점 (scan / pattern-report)
stock_scanner/
  config.py                 설정 (환경변수 오버라이드)
  universe.py               S&P500 + 나스닥100 실제 구성종목 (Wikipedia 표)
  providers.py              yfinance / CSV + 신선도·완성 봉 검사 (ET 기준)
  indicators.py             L2KDJ, MACD, RSI, OBV, CMF
  classify.py               바닥권 1·2·3단계 + 점수
  tracking.py               SQLite 패턴 추적 (전 종목 저장, 성적표)
  report.py                 Excel 보고서
tests/test_scanner.py       단위 테스트
```

## 한계

- yfinance는 비공식 무료 경로라 지연·누락이 있다. 검사는 이를 걸러낼 뿐
  정확도를 보장하지 않는다.
- Massive 무료 플랜은 분당 5회·2년치 제한이 있다. grouped daily bars로
  날짜당 1회 호출해 `data/massive_cache.json`에 캐시하므로, 처음 한 번은
  약 500거래일치 수집에 100분 안팎 걸리고 이후에는 하루 1회면 된다.
  키는 환경변수 `MASSIVE_API_KEY`로만 받는다. 조정주가 캐시는 분할·배당 뒤
  과거 가격이 달라질 수 있어 한 달에 한 번쯤 캐시를 지우고 다시 받는다.
- Wikipedia 구성종목 표는 공식 발표와 시차가 있을 수 있다.
- 백테스트가 아직 없다. 성적표 표본이 쌓이기 전 점수 가중치는 미검증이다.
- 생존편향: 현재 구성종목만 보므로 과거 성과 해석에 주의.

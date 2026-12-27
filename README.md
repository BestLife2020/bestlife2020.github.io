# 반도체 3배(SOXL) / 인버스(SOXS) 매매 시뮬레이션 대시보드

- 거시경제(금리·스프레드·CPI·실업률, FRED), RSI·볼린저밴드(SOXX 기준)
- 전략: SOXX의 RSI/볼린저밴드 신호로 SOXL ↔ SOXS ↔ 현금 전환
- 과거 2년 백테스트(RSI·BB 단독 vs 거시 필터 추가) + 향후 2년 몬테카를로(약세/기본/강세)

## 배포
1. 이 폴더 전체(.github 포함)를 저장소 루트에 push
2. Settings → Pages → Branch: main / root
3. Settings → Actions → General → Workflow permissions → Read and write 선택 후, Actions 탭 → `update-data` → Run workflow (이후 평일 자동 갱신)

로컬 실행: `pip install -r requirements.txt && python scripts/update.py` 후 `index.html` 열기.
`python scripts/update.py --demo` 는 합성 데모 데이터(화면에 DEMO 표시)입니다.
전략 파라미터는 `scripts/update.py` 상단 `P` 에서 수정합니다.

⚠️ 교육·연구용입니다. 3배 레버리지 ETF는 일일 복리 손실로 장기 보유 시 큰 손실이 날 수 있으며 투자 권유가 아닙니다.

## 나스닥 일일 Top10 (`screener.html`)
`scripts/screener.py` — 거래량·거래대금 증가 + 당일 상승 종목 10개 선정. 분기 매출·순이익, RSI·볼린저밴드, 최근 한 달 뉴스 3건(헤드라인+링크)은 참고용 표시.
`python scripts/screener.py --demo` 로 합성 데이터 테스트.

## 개발 목록 구성 (2026-12-27)
`index.html`(목록) · `soxl.html`(기존 첫 화면) · `screener.html` · `predict.html` · `streak3.html`
첫 페이지는 3일 하락 매수·상승 매도 (나스닥 시총 10, 평일 22:00 KST)
3일 매매 봇은 `bot/` (PC에서 실행, `.env` 는 커밋 금지)

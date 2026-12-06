"""테스트 공통 설정: 회사 정보 자동 갱신(나라장터 조회·파일 생성)을 끈다. 갱신 자체는 test_company_refresh.py가 검사한다."""
import os

os.environ.setdefault("BID_REVIEW_COMPANY_REFRESH", "0")
os.environ.setdefault("BID_REVIEW_WEB_SEARCH", "0")  # 테스트에서 유료 웹 검색을 하지 않는다
os.environ.setdefault("BID_REVIEW_G2B_CONTEXT", "0")  # 테스트에서 CrewAI 실행 후 나라장터·유사 사업 조회를 하지 않는다
os.environ.setdefault("BID_REVIEW_INDEX_RUN_DOCS", "0")  # 일반 테스트는 실제 outputs/rag 색인에 문서를 넣지 않는다(LT-01 통합 테스트만 임시 폴더에서 켬)

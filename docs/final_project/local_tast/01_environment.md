# 01. 실행 환경 및 사전 점검

## 확인된 로컬 환경

| 항목 | 확인값 | 확인일 |
|---|---|---|
| 운영체제 | macOS | |
| Python | 3.12.5 (`.venv`) | |
| 실행 방식 | VS Code 터미널에서 로컬 CLI 실행 | |
| 모델 실행 | `OPENAI_API_KEY`를 사용한 CrewAI/OpenAI live 모드 | |
| OCR | Tesseract 5.5.5, `kor` + `eng`, `pytesseract` | |
| RAG | `outputs/rag` 로컬 색인 | |

## 실행 전 확인

- [ ] 새 테스트 RFP PDF를 준비했다.
- [ ] 입력 파일의 출처·용도·민감정보 포함 여부를 확인했다.
- [ ] `.env`의 `OPENAI_API_KEY`가 live 실행에 사용 가능한 상태다.
- [ ] live 실행 시 API 비용이 발생함을 확인했다.
- [ ] 결과를 보관할 출력 폴더를 정했다.

## 기본 실행 명령

```bash
# 모델/API 호출 없이 PDF 추출·규칙 흐름만 확인
.venv/bin/python run.py --mode offline --save-intermediate

# CrewAI + OpenAI 모델 호출 포함
.venv/bin/python run.py --mode live --save-intermediate
```

- 새 RFP는 `data/input/`에 넣어 실행한다.
- 결과는 `outputs/offline/` 또는 `outputs/live/`에 저장된다.


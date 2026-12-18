# 통로 한 장 v2 (Streamlit + RAG + 공용 기록)

```bash
pip install -r requirements.txt      # 1) 설치 (Python 3.10+)
cp .env.example .env                 # 2) 선택: Sheets·Gemini 쓸 때만 값 입력 (비워 두면 SQLite·추출형 답변)
streamlit run app.py                 # 3) 실행 → http://localhost:8501
```

- 평가 재현: `python eval_qa.py --mode v1` / `--mode v2` / `--mode v2 --set holdout` → 결과는 `eval/`, 요약은 `eval_results.md`
- 구성: `app.py`(STEP 1~5) · `core/`(checklist·risk·rag·storage·llm) · `docs/`(RAG 근거 문서 3개) · `SKILL.md`(AI 활용 투명성 기록 스킬)
- 주의: 위험도 3×3 기준은 팀 설정값이며, `docs/` 법령 발췌본은 국가법령정보센터 원문 대조가 필요합니다. 법률 자문이 아닙니다.

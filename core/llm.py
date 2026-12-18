"""(선택) Gemini로 답변 문장 다듬기. GEMINI_API_KEY 가 없으면 호출하지 않는다.

- 이번 프로젝트 평가(eval_qa.py)는 이 모듈 없이 추출형 답변으로만 실행했다.
- 키는 .env 또는 환경변수에서만 읽고, 화면·로그에 출력하지 않는다.
"""
from __future__ import annotations

import json
import os
import urllib.request

from .rag import NO_EVIDENCE

MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
PROMPT = """너는 물류창고 통로 안전 도우미다. 아래 [근거]에 있는 내용만으로 한국어 2문장 이내로 답하라.
[근거]에 답이 없으면 정확히 "{no}" 라고만 답하라. 조문 번호는 [근거]에 적힌 것만 쓴다.
[질문] {q}
[근거]
{ctx}"""


def available() -> bool:
    return bool(os.getenv("GEMINI_API_KEY"))


def rewrite(q: str, evidence: list[str]) -> str | None:
    key = os.getenv("GEMINI_API_KEY")
    if not key or not evidence:
        return None
    body = {"contents": [{"parts": [{"text": PROMPT.format(no=NO_EVIDENCE, q=q, ctx="\n".join(evidence))}]}],
            "generationConfig": {"temperature": 0}}
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
        data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            out = json.loads(r.read())
        return out["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception:
        return None  # 실패 시 추출형 답변 그대로 사용

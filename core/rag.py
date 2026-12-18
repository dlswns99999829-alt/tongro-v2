"""docs/ 기반 법령·매뉴얼 근거 검색 Q&A (추출형 RAG).

- LLM 키가 없어도 동작한다: BM25로 찾은 문서 원문 문장을 그대로 인용한다.
- mode="v1": 1차 구현(고정 길이 청킹, 임계값 없음) — 평가 기준선으로 보존
- mode="v2": 개선 구현 (eval_results.md 참고)
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

DOCS_DIR = Path(__file__).resolve().parent.parent / "docs"
NO_EVIDENCE = "근거 문서 없음(확인 필요)"


@dataclass
class Chunk:
    text: str
    source: str
    article: str = ""      # 예: "제22조 (통로의 설치)"
    tokens: list = field(default_factory=list)


def tokenize(s: str) -> list[str]:
    s = s.lower()
    toks = re.findall(r"제\d+조(?:의\s?\d+)?|\d+(?:\.\d+)?", s)
    for word in re.findall(r"[가-힣]+", s):
        if len(word) == 1:
            toks.append(word)
        toks += [word[i:i + 2] for i in range(len(word) - 1)]
    toks += re.findall(r"[a-z]+", s)
    return toks


class BM25:
    def __init__(self, docs: list[list[str]], k1=1.5, b=0.75):
        self.docs, self.k1, self.b = docs, k1, b
        self.N = len(docs)
        self.avg = sum(map(len, docs)) / max(self.N, 1)
        self.tf = [Counter(d) for d in docs]
        df = Counter(t for d in docs for t in set(d))
        self.idf = {t: math.log(1 + (self.N - n + 0.5) / (n + 0.5)) for t, n in df.items()}

    def scores(self, q: list[str]) -> list[float]:
        out = []
        for d, tf in zip(self.docs, self.tf):
            s = 0.0
            for t in q:
                if t not in tf:
                    continue
                f = tf[t]
                s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * len(d) / self.avg))
            out.append(s)
        return out


# ---------------------------------------------------------------- v1 청킹
def chunk_v1(size=300, overlap=60) -> list[Chunk]:
    chunks = []
    for p in sorted(DOCS_DIR.glob("*.md")):
        text = re.sub(r"\s+", " ", p.read_text(encoding="utf-8"))
        i = 0
        while i < len(text):
            piece = text[i:i + size]
            m = re.search(r"제\d+조 \([^)]*\)", piece)
            chunks.append(Chunk(piece, p.name, m.group(0) if m else ""))
            i += size - overlap
    return chunks


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.다])\s+|(?=[①②③④⑤])|(?=\s\d\.\s)", text)
    return [p.strip() for p in parts if len(p.strip()) > 8]


RISK_RE = re.compile(r"가능성\s*(?:이|은|을)?\s*(\d).{0,12}?중대성\s*(?:이|은|을)?\s*(\d)")


def risk_answer(q: str):
    from .risk import level, score
    m = RISK_RE.search(q)
    if not m:
        return None
    L, S = int(m.group(1)), int(m.group(2))
    p = score(L, S)
    name, todo = level(p)
    return dict(answer=f"{L}×{S} = {p}점 → {name} ({todo})",
                citations=[("물류창고_통로안전_운영매뉴얼_1조.md", "1. 위험도 산정 기준 (팀 설정값)")],
                evidence=["6~9점: 높음 / 3~4점: 보통 / 1~2점: 낮음"], route="calc", top_score=None)


class Retriever:
    def __init__(self, mode: str = "v2"):
        self.mode = mode
        self.chunks = chunk_v1() if mode == "v1" else chunk_v2()
        for c in self.chunks:
            c.tokens = tokenize((c.article + " ") * 2 + c.text) if mode != "v1" else tokenize(c.text)
        self.bm25 = BM25([c.tokens for c in self.chunks])

    def search(self, q: str, k: int = 3):
        sc = self.bm25.scores(tokenize(q))
        if self.mode != "v1":
            sc = boost_v2(q, self.chunks, sc)
        order = sorted(range(len(sc)), key=lambda i: -sc[i])[:k]
        return [(self.chunks[i], sc[i]) for i in order]

    def ask(self, q: str) -> dict:
        r = risk_answer(q) if self.mode == "v1" else risk_answer_v2(q)
        if r:
            return r
        hits = self.search(q)
        top, s = hits[0]
        if self.mode != "v1":
            guard = guard_v2(q, hits)
            if guard:
                return guard
        qt = set(tokenize(q))
        sents = sorted(sentences(top.text), key=lambda x: -len(qt & set(tokenize(x))))[:2]
        return dict(answer=" ".join(sents), citations=[(top.source, top.article or "(조문 표시 없음)")],
                    evidence=[h[0].text[:160] for h in hits], route="rag", top_score=round(s, 2))


# ---------------------------------------------------------------- v2 (개선)
# 개선 1: 구조 인식 청킹 — "## 제N조 (제목)" / "### 4-4. 제목" 단위로 자르고 제목을 메타데이터로 보존
def chunk_v2() -> list[Chunk]:
    chunks = []
    for p in sorted(DOCS_DIR.glob("*.md")):
        cur_title, buf = "", []
        def flush():
            body = re.sub(r"\s+", " ", " ".join(buf)).strip()
            if body and cur_title:
                chunks.append(Chunk(body, p.name, cur_title))
        for line in p.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^#{2,3}\s+(.*)", line)
            if m:
                flush()
                cur_title, buf = m.group(1).strip(), []
            elif not line.startswith("# "):
                buf.append(line)
        flush()
    return chunks


# 개선 2: 질문에 조문 번호가 있으면 그 조문을, 질문 단어가 조문 제목에 있으면 가산점
def boost_v2(q, chunks, sc):
    arts = set(re.findall(r"제\d+조", q))
    qwords = [w for w in re.findall(r"[가-힣]{2,}", q)]
    out = []
    for c, s in zip(chunks, sc):
        title = c.article
        if any(a in title for a in arts):
            s += 10
        s += 1.5 * sum(1 for w in qwords if w[:2] in title)
        out.append(s)
    return out


# 개선 3: 환각 차단 가드
NEG_PAT = re.compile(r"수록하지 않았다|두지 않는다|따로 확인해야|확인 필요")
SCOPE_RULES = [  # (청크에 이 말이 있으면, 질문에 이 말이 있을 때, 적용 범위 불일치)
    ("부두ㆍ안벽", ("창고", "공장", "제조"), "부두·안벽 하역작업장 대상 조문이라 물류창고 통로에 그대로 적용할 수 없음"),
]
STOP = {"알려줘", "알려", "어떻게", "어떤", "무엇", "근거", "조문", "기준", "이상", "최소", "있어", "해야",
        "하나", "써도", "되나", "몇", "이면", "이야", "있으면", "조치해", "이내에는", "없어야",
        # 2차-b: 일반 동사·서술어는 핵심어에서 제외 (Q8 과잉 거부 수정)
        "조치", "떨어져", "떨어", "놓여", "생기면", "하면", "되면", "해도", "될까", "돼"}
UNIT_RE = re.compile(r"(럭스|미터|센티미터|킬로그램|명|일|시간|퍼센트)")


def _josa_strip(w):
    return re.sub(r"(은|는|이|가|을|를|의|에|에서|으로|로|과|와|도|이야|이면|하나|해야|해|야)$", "", w)


def guard_v2(q, hits):
    top, s = hits[0]
    ctx = " ".join(h[0].text + " " + h[0].article for h in hits[:2])
    # (a) 점수가 너무 낮으면 근거 없음
    if s < 6:
        return _refuse("검색 점수가 기준(6) 미만", hits)
    # (e) 2차-b: 수치를 묻는 질문은 근거 청크에 같은 단위의 숫자가 있어야 답한다 (Q10 수정)
    unit_q = UNIT_RE.findall(q)
    if unit_q and re.search(r"몇|최소|얼마", q):
        if not re.search(r"\d+(?:\.\d+)?\s*" + unit_q[-1], top.text):
            return _refuse(f"질문이 묻는 '{unit_q[-1]}' 단위 수치가 최상위 근거({top.article})에 없음", hits)
    # (b) 적용 범위가 다른 조문(예: 부두·안벽)을 창고 질문에 쓰지 않음
    for key, qwords, why in SCOPE_RULES:
        if key in top.text and any(w in q for w in qwords):
            return _refuse(f"{top.article}: {why}", hits)
    # (c) 문서가 스스로 '미수록/확인 필요'라고 밝힌 내용을 묻는 경우
    for sent in sentences(top.text):
        if NEG_PAT.search(sent) and len(set(tokenize(q)) & set(tokenize(sent))) >= 4:
            return _refuse(f"문서에 '{sent[:40]}…'라고 명시", hits)
    # (d-0) 3차: 질문이 문서에 있는 조문 번호를 직접 지목하면 핵심어 검사를 건너뜀 (H1 과잉 거부 수정)
    named = re.findall(r"제\d+조", q)
    if named and any(n + " " in top.article + " " for n in named):
        return None
    # (d) 질문 핵심어가 근거 청크 2개 어디에도 없으면 근거 없음
    words = {_josa_strip(w) for w in re.findall(r"[가-힣]{2,}", q)} - STOP
    missing = [w for w in words if len(w) >= 2 and w[:2] not in ctx]
    if missing and len(missing) / max(len(words), 1) > 0.34:
        return _refuse(f"질문 핵심어 {missing}가 근거 문서에 없음", hits)
    return None


def _refuse(reason, hits):
    return dict(answer=f"{NO_EVIDENCE} — {reason}. 국가법령정보센터 원문 또는 담당자 확인이 필요합니다.",
                citations=[], evidence=[h[0].article + ": " + h[0].text[:120] for h in hits], route="guard",
                top_score=round(hits[0][1], 2))


# 개선 4: "N점은 무슨 등급?" 같은 점수만 묻는 질문, 범위 밖 값도 처리
def risk_answer_v2(q):
    m = RISK_RE.search(q)
    if m and not all(1 <= int(x) <= 3 for x in m.groups()):
        return dict(answer="가능성·중대성은 1~3 사이 값만 씁니다(팀 설정 3×3 기준).", citations=[
            ("물류창고_통로안전_운영매뉴얼_1조.md", "1. 위험도 산정 기준 (팀 설정값)")], evidence=[], route="calc",
            top_score=None)
    if m:
        return risk_answer(q)
    m2 = re.search(r"(\d)\s*점(?:은|이면|이)?\s*.{0,8}(등급|높음|보통|낮음)", q)
    if m2:
        from .risk import level
        p = int(m2.group(1))
        if p in (5, 7, 8) or not 1 <= p <= 9:
            return dict(answer=f"{p}점은 3×3 곱셈으로 나오지 않는 값입니다.", citations=[
                ("물류창고_통로안전_운영매뉴얼_1조.md", "1. 위험도 산정 기준 (팀 설정값)")], evidence=[],
                route="calc", top_score=None)
        name, todo = level(p)
        return dict(answer=f"{p}점 → {name} ({todo})", citations=[
            ("물류창고_통로안전_운영매뉴얼_1조.md", "1. 위험도 산정 기준 (팀 설정값)")], evidence=[],
            route="calc", top_score=None)
    return None

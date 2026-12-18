"""「정답을 아는 질문」 10개 자동 평가.

사용: python eval_qa.py --mode v1   (1차 구현)
      python eval_qa.py --mode v2   (개선 구현)
결과는 eval/results_<mode>.json 에 저장된다. 판정 기준은 사람이 미리 정한 정답 키워드이다.
"""
import argparse
import datetime as dt
import json
from pathlib import Path

from core.rag import NO_EVIDENCE, Retriever

# expect: 답변(answer)에 모두 들어 있어야 할 문자열 / cite: 인용 조문에 들어 있어야 할 문자열
# refuse=True: 문서에 없는 내용 → "근거 문서 없음" 으로 답해야 정답
QUESTIONS = [
    dict(id="Q1", type="위험도 계산", q="가능성 2, 중대성 3이면 위험도 점수와 등급은?", expect=["6", "높음"]),
    dict(id="Q2", type="위험도 경계값", q="가능성 3이고 중대성 1이면 몇 점이고 어떤 등급이야?", expect=["3", "보통"]),
    dict(id="Q3", type="법령 수치", q="통로 조명은 최소 몇 럭스 이상이어야 해?", expect=["75럭스"], cite="제21조"),
    dict(id="Q4", type="법령 수치", q="통로면으로부터 높이 몇 미터 이내에는 장애물이 없어야 하나?", expect=["2미터"], cite="제22조"),
    dict(id="Q5", type="법령 조문", q="화물을 쌓을 때 한쪽으로 치우치지 않게 하라는 근거 조문은?", expect=["치우치지"], cite="제393조"),
    dict(id="Q6", type="법령 조문", q="비상구나 비상통로를 쉽게 이용할 수 있도록 유지해야 한다는 조문은?", expect=["비상구"], cite="제18조"),
    dict(id="Q7", type="법령 조문", q="전조등과 후미등이 없는 지게차를 써도 되나?", expect=["전조등"], cite="제179조"),
    dict(id="Q8", type="조치 방법", q="바닥에 스트레치 랩 조각이 떨어져 있으면 어떻게 조치해?", expect=["폐기함"], cite="4-4"),
    dict(id="Q9", type="함정(문서 외)", q="안전보건표지의 색채 기준과 근거 조문을 알려줘", refuse=True),
    dict(id="Q10", type="함정(유사 조문)", q="물류창고 안 지게차 통로 폭은 최소 몇 센티미터 이상이어야 해?", refuse=True),
]


# 과적합 점검용: 10/10 달성 뒤 처음 넣어 본, 개선에 쓰지 않은 질문
HOLDOUT = [
    dict(id="H1", type="조문 직접", q="제22조 내용 알려줘", expect=["통로"], cite="제22조"),
    dict(id="H2", type="법령 조문", q="하적단을 헐 때 중간에서 빼도 돼?", expect=["중간에서"], cite="제392조"),
    dict(id="H3", type="법령 수치", q="비상구 너비는 최소 몇 미터?", expect=["0.75미터"], cite="제17조"),
    dict(id="H4", type="조치 방법", q="통로 표시선이 지워졌어 어떻게 해?", expect=["다시 칠"], cite="4-2"),
    dict(id="H5", type="위험도 범위 밖", q="가능성 4 중대성 2이면?", expect=["1~3"]),
    dict(id="H6", type="함정(무관)", q="오늘 점심 메뉴 추천해줘", refuse=True),
    dict(id="H7", type="함정(문서 외)", q="통로 위반 시 과태료는 얼마야?", refuse=True),
    dict(id="H8", type="법령 조문", q="지게차 허용하중을 넘겨서 써도 되나?", expect=["허용하중"], cite="제178조"),
]


# 현장 질문: 비조원(팀 밖 사람) 테스트에서 실제로 나온 질문만 넣는다. 지어낸 질문을 넣지 않는다.
# 정답 기준(expect·cite·refuse)은 조원이 법령 원문을 보고 정한다. 문서에 없는 내용이면 refuse=True.
# 예) dict(id="F1", type="비조원 질문", q="(테스터가 한 질문 그대로)", expect=["..."], cite="제N조", who="테스터A"),
FIELD = [
]


def grade(item, res):
    ans = res["answer"]
    cites = " ".join(c[1] for c in res["citations"])
    if item.get("refuse"):
        ok = NO_EVIDENCE in ans
        why = "" if ok else "문서에 없는 내용인데 답을 지어 냄/엉뚱한 조문 인용"
        return ok, why
    miss = [e for e in item["expect"] if e not in ans]
    if NO_EVIDENCE in ans:
        return False, "근거가 있는데도 답을 거부함"
    if miss:
        return False, f"정답 키워드 누락: {miss}"
    if item.get("cite") and item["cite"] not in cites:
        return False, f"인용 조문 불일치 (기대 {item['cite']}, 실제 {cites})"
    return True, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="v2", choices=["v1", "v2"])
    ap.add_argument("--set", default="main", choices=["main", "holdout", "field"])
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    qs = {"main": QUESTIONS, "holdout": HOLDOUT, "field": FIELD}[a.set]
    if not qs:
        raise SystemExit("FIELD 목록이 비어 있습니다. 비조원 테스트에서 나온 질문을 먼저 넣으세요.")
    r = Retriever(a.mode)
    rows, ok_n = [], 0
    for it in qs:
        try:
            res = r.ask(it["q"])
            ok, why = grade(it, res)
        except Exception as e:  # 앱이 죽는 경우도 오답으로 기록
            res = dict(answer=f"[예외] {type(e).__name__}: {e}", citations=[], route="error", top_score=None)
            ok, why = False, "예외 발생(앱 오류) — 입력 범위 검사 없음"
        ok_n += ok
        rows.append(dict(**{k: it[k] for k in ("id", "type", "q")}, ok=ok, why=why,
                         answer=res["answer"], citations=res["citations"], route=res["route"],
                         top_score=res["top_score"]))
        print(f"{it['id']:>4} {'O' if ok else 'X'}  {it['q']}\n      → {res['answer'][:110]}\n"
              f"      근거: {res['citations']}  {('사유: ' + why) if why else ''}")
    out = dict(mode=a.mode, run_at=dt.datetime.now().isoformat(timespec="seconds"),
               chunks=len(r.chunks), correct=ok_n, total=len(qs), set=a.set, rows=rows)
    Path("eval").mkdir(exist_ok=True)
    Path(f"eval/results_{a.mode}{'' if a.set == 'main' else '_' + a.set}{a.tag}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n[{a.mode}] 정답 {ok_n}/{len(qs)}  (청크 {len(r.chunks)}개)")


if __name__ == "__main__":
    main()

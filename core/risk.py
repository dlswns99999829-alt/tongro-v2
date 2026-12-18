"""3×3 위험도 계산과 TBM 일지 생성 (팀 설정 기준)."""
from __future__ import annotations

from .checklist import ITEM_BY_NO

LEVELS = [(6, "높음", "오늘 작업 전 조치"), (3, "보통", "이번 주 안에 개선"), (1, "낮음", "다음 점검 때 확인")]


def score(likelihood: int, severity: int) -> int:
    if not (1 <= int(likelihood) <= 3 and 1 <= int(severity) <= 3):
        raise ValueError("가능성·중대성은 1~3 정수여야 합니다")
    return int(likelihood) * int(severity)


def level(points: int) -> tuple[str, str]:
    for cut, name, todo in LEVELS:
        if points >= cut:
            return name, todo
    raise ValueError(points)


def ranked(answers: dict) -> list[dict]:
    """answers: {no: {status, L, S, memo}} → 미흡 항목을 위험도 순으로.
    정렬: 점수 내림차순 → 중대성 내림차순 → 항목 번호 오름차순."""
    rows = []
    for no, a in answers.items():
        if a.get("status") != "미흡":
            continue
        p = score(a["L"], a["S"])
        name, todo = level(p)
        rows.append(dict(no=no, item=ITEM_BY_NO[no], L=a["L"], S=a["S"], score=p,
                         level=name, todo=todo, memo=a.get("memo", "")))
    rows.sort(key=lambda r: (-r["score"], -r["S"], r["no"]))
    return rows


def tbm_text(meta: dict, top: list[dict], owners: dict, dues: dict, slogan: str) -> str:
    lines = [
        "[작업 전 안전점검회의(TBM) 일지]",
        f"일시: {meta.get('when','')}  구역: {meta.get('zone','')}",
        f"진행: {meta.get('inspector','')}  인원: {meta.get('crew','')}명",
        "",
    ]
    if not top:
        lines.append("오늘 미흡 항목 없음 — 통로 상태 양호")
    for i, r in enumerate(top, 1):
        it = r["item"]
        lines += [
            f"{i}. {it['text']} [{r['level']} {r['L']}×{r['S']}={r['score']}]",
            f"   현장: {r['memo'] or '-'}",
            f"   조치: {it['action']}",
            f"   담당: {owners.get(r['no'],'') or '-'} / 기한: {dues.get(r['no'],'') or r['todo']}",
            f"   근거: {it['basis'][0][0]}",
        ]
    lines += ["", f"오늘의 구호: {slogan}", "※ 위험도 기준(3×3)은 팀 설정값입니다."]
    return "\n".join(lines)

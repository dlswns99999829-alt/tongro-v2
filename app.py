"""통로 한 장 v2 — 통로 점검 → 3×3 위험도 → TBM 일지 → 법령 근거 Q&A(RAG) → 공용 기록·관리자 대시보드.

실행: streamlit run app.py
"""
from __future__ import annotations

import datetime as dt
import random

import altair as alt
import pandas as pd
import streamlit as st

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

from core import llm
from core.checklist import ITEM_BY_NO, ITEMS
from core.rag import NO_EVIDENCE, Retriever
from core.risk import level, ranked, score, tbm_text
from core.storage import get_store

KST = dt.timezone(dt.timedelta(hours=9))  # 클라우드 서버(UTC)에서도 한국 시간으로 기록

NAVY, YELLOW, RED, GREEN, ORANGE = "#1E293B", "#F59E0B", "#EF4444", "#16A34A", "#F97316"
st.set_page_config(page_title="통로 한 장 v2", page_icon="🟨", layout="wide")

st.markdown(f"""
<style>
html, body, [class*="css"], .stMarkdown, .stTextInput, button {{
  font-family: 'Pretendard','Noto Sans KR','Noto Sans CJK KR','Malgun Gothic',sans-serif; }}
.block-container {{ padding-top: 1.4rem; max-width: 1180px; }}
header[data-testid="stHeader"] {{ display:none; }}
.hero {{ background:{NAVY}; color:#fff; border-radius:14px; padding:22px 28px 18px; margin-bottom:14px; }}
.hero .kicker {{ color:#CBD5E1; font-size:13px; letter-spacing:.02em; }}
.hero h1 {{ color:#fff; font-size:34px; margin:4px 0 2px; font-weight:800; }}
.hero .sub {{ color:#E2E8F0; font-size:15px; }}
.dash {{ height:8px; margin-top:14px; background:repeating-linear-gradient(90deg,{YELLOW} 0 34px,transparent 34px 52px); }}
.pill {{ display:inline-block; padding:2px 10px; border-radius:999px; font-size:12px; font-weight:700; }}
.p-high {{ background:#FEE2E2; color:#B91C1C; }} .p-mid {{ background:#FFEDD5; color:#C2410C; }}
.p-low {{ background:#DCFCE7; color:#15803D; }} .p-gray {{ background:#E2E8F0; color:#334155; }}
.card {{ background:#fff; border:1px solid #E2E8F0; border-radius:12px; padding:14px 16px; margin-bottom:10px; }}
.card.bad {{ border-left:5px solid {RED}; }}
.cite {{ background:#FFFBEB; border:1px dashed {YELLOW}; border-radius:10px; padding:10px 12px; font-size:14px; }}
.refuse {{ background:#F1F5F9; border:1px solid #94A3B8; border-radius:10px; padding:12px; }}
.matrix td {{ width:92px; height:62px; text-align:center; border-radius:8px; font-weight:700; font-size:13px; }}
.small {{ color:#64748B; font-size:12.5px; }}
div[data-testid="stMetricValue"] {{ font-size:28px; }}
</style>
<div class="hero">
  <div class="kicker">중앙대 ICT안전학과 1조 · 생성형 AI 활용실습 최종 프로젝트</div>
  <h1>통로 한 장 v2</h1>
  <div class="sub">작업 전 5분 통로 점검 → 3×3 위험도 → TBM 일지 → 법령 근거 Q&A → 공용 기록·관리자 대시보드</div>
  <div class="dash"></div>
</div>
""", unsafe_allow_html=True)

PRESET = {  # 가상 예시 점검 (프로젝트 1 시연과 같은 상황)
    "01": ("미흡", 3, 2, "출고 대기 팔레트 3개가 표시선 안에 있음"),
    "02": ("미흡", 2, 2, "지게차 바퀴 자국으로 표시선이 지워짐"),
    "03": ("미흡", 2, 3, "랙 옆 박스 5단, 위 2단 기울어짐"),
    "04": ("미흡", 2, 2, "스트레치 랩 조각이 바닥에 떨어져 있음"),
    "06": ("미흡", 2, 3, "B동 교차 구간 보행 표시 없음"),
}


def load_preset(blank=False):
    for it in ITEMS:
        no = it["no"]
        stt, L, S, memo = ("양호", it["L"], it["S"], "") if blank else PRESET.get(no, ("양호", it["L"], it["S"], ""))
        st.session_state[f"st_{no}"], st.session_state[f"L_{no}"] = stt, L
        st.session_state[f"S_{no}"], st.session_state[f"memo_{no}"] = S, memo


if "init" not in st.session_state:
    load_preset()
    st.session_state.update(init=True, qa_hist=[], zone="가상 물류창고 B동 2층 주통로", inspector="관리감독자 A",
                            when=dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M"), crew=6)


@st.cache_resource
def retriever():
    return Retriever("v2")


@st.cache_resource(ttl=600, show_spinner=False)
def store():
    try:
        sec = st.secrets
        _ = len(sec)
    except Exception:
        sec = None
    return get_store(sec)


def pill(lv):
    return {"높음": "p-high", "보통": "p-mid", "낮음": "p-low"}.get(lv, "p-gray")


# ------------------------------------------------------------ 점검 메타
c1, c2, c3, c4, c5 = st.columns([2.2, 1.4, 1.4, 0.8, 1.2])
c1.text_input("사업장·구역", key="zone")
c2.text_input("점검자(직책·이니셜만)", key="inspector", help="개인정보 보호를 위해 실명 대신 직책·이니셜을 씁니다")
c3.text_input("점검 일시", key="when")
c4.number_input("작업 인원", 1, 200, key="crew")
with c5:
    st.write("")
    b1, b2 = st.columns(2)
    if b1.button("예시", help="가상 물류창고 예시 점검 불러오기", width='stretch'):
        load_preset(); st.rerun()
    if b2.button("새 점검", width='stretch'):
        load_preset(blank=True); st.rerun()

# 양호로 바꾸면 가능성·중대성·메모 입력칸이 화면에서 빠지고, Streamlit이 그 값을 지워 KeyError가 난다.
# 매번 값을 다시 넣어 두면 입력칸이 숨겨져도 값이 유지된다. (12/18 비조원 테스트에서 발견)
for it in ITEMS:
    for k, d in ((f"L_{it['no']}", it["L"]), (f"S_{it['no']}", it["S"]), (f"memo_{it['no']}", "")):
        st.session_state[k] = st.session_state.get(k, d)

answers = {it["no"]: dict(status=st.session_state[f"st_{it['no']}"], L=st.session_state[f"L_{it['no']}"],
                          S=st.session_state[f"S_{it['no']}"], memo=st.session_state[f"memo_{it['no']}"])
           for it in ITEMS}
rows = ranked(answers)
top3 = rows[:3]

tabs = st.tabs(["STEP 1  통로 점검", "STEP 2  위험도", "STEP 3  TBM 일지", "STEP 4  법령·조치 Q&A",
                "STEP 5  기록·대시보드"])

# ------------------------------------------------------------ STEP 1
with tabs[0]:
    n_bad = sum(a["status"] == "미흡" for a in answers.values())
    st.markdown(f"#### 통로 점검 10항목 <span class='small'>미흡이면 가능성·중대성을 현장에 맞게 고치세요 · "
                f"기본값은 팀 설정값 · 미흡 {n_bad}건</span>", unsafe_allow_html=True)
    for it in ITEMS:
        no = it["no"]
        bad = st.session_state[f"st_{no}"] == "미흡"
        with st.container(border=True):
            a, b = st.columns([3.2, 2.8])
            a.markdown(f"**{no}  {it['text']}**  \n<span class='small'>위험: {it['hazard']}</span>",
                       unsafe_allow_html=True)
            b.radio("상태", ["양호", "미흡", "해당없음"], key=f"st_{no}", horizontal=True,
                    label_visibility="collapsed")
            if bad:
                x, y, z, w = st.columns([1, 1, 1.1, 4])
                x.selectbox("가능성", [1, 2, 3], key=f"L_{no}")
                y.selectbox("중대성", [1, 2, 3], key=f"S_{no}")
                p = score(st.session_state[f"L_{no}"], st.session_state[f"S_{no}"])
                lv, _ = level(p)
                z.markdown(f"<br><span class='pill {pill(lv)}'>{lv} {p}</span>", unsafe_allow_html=True)
                w.text_input("현장 메모", key=f"memo_{no}", placeholder="예: 출고 대기 팔레트 3개")

# ------------------------------------------------------------ STEP 2
with tabs[1]:
    st.markdown("#### 위험도 판정 <span class='small'>위험도 = 가능성(1–3) × 중대성(1–3) · 6점 이상 높음, 3–4점 보통, "
                "1–2점 낮음 (팀 설정값)</span>", unsafe_allow_html=True)
    n_high = sum(r["level"] == "높음" for r in rows)
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("높음", n_high); m2.metric("보통", sum(r["level"] == "보통" for r in rows))
    m3.metric("낮음", sum(r["level"] == "낮음" for r in rows))
    m4.metric("응답", f"{sum(a['status'] != '' for a in answers.values())}/10")
    if n_high:
        st.error(f"작업 시작 전에 조치가 필요합니다 — 높음 {n_high}건")
    elif rows:
        st.warning("높음은 없습니다. 보통 항목은 이번 주 안에 개선하세요.")
    else:
        st.success("미흡 항목이 없습니다.")
    left, right = st.columns([1.05, 1.6])
    with left:
        cell = {(r["L"], r["S"]): [] for r in rows}
        for r in rows:
            cell[(r["L"], r["S"])].append(r["no"])
        html = "<table class='matrix'><tr><td></td>" + "".join(f"<td class='small'>가능성 {l}</td>" for l in (1, 2, 3)) + "</tr>"
        for s in (3, 2, 1):
            html += f"<tr><td class='small'>중대성 {s}</td>"
            for l in (1, 2, 3):
                p = l * s
                bg = "#FEE2E2" if p >= 6 else "#FFEDD5" if p >= 3 else "#DCFCE7"
                ids = " ".join(cell.get((l, s), []))
                html += f"<td style='background:{bg}'>{ids}<br><span class='small'>{p}</span></td>"
            html += "</tr>"
        st.markdown("**3×3 위험성 매트릭스** <span class='small'>칸 안 번호 = 미흡 항목</span>" + html + "</table>",
                    unsafe_allow_html=True)
    with right:
        for i, r in enumerate(rows, 1):
            it = r["item"]
            st.markdown(f"<div class='card bad'><b>{i}위 {it['text']}</b> <span class='pill {pill(r['level'])}'>"
                        f"{r['level']} {r['L']}×{r['S']}={r['score']}</span><br><span class='small'>현장: "
                        f"{r['memo'] or '-'}<br>조치: {it['action']} · 기한: {r['todo']}<br>근거: "
                        f"{it['basis'][0][0]}</span></div>", unsafe_allow_html=True)

# ------------------------------------------------------------ STEP 3
with tabs[2]:
    st.markdown("#### 오늘의 TBM 일지 <span class='small'>위험도 높은 순 상위 3개 · 같은 점수면 중대성 큰 것 먼저</span>",
                unsafe_allow_html=True)
    owners, dues = {}, {}
    for i, r in enumerate(top3, 1):
        with st.container(border=True):
            a, b, c = st.columns([3.4, 1.2, 1.2])
            a.markdown(f"**{i}. {r['item']['text']}** <span class='pill {pill(r['level'])}'>{r['level']} "
                       f"{r['score']}</span><br><span class='small'>{r['item']['action']}</span>",
                       unsafe_allow_html=True)
            owners[r["no"]] = b.text_input("담당", key=f"own_{r['no']}", placeholder="예: A조장")
            dues[r["no"]] = c.text_input("기한", key=f"due_{r['no']}", placeholder=r["todo"])
    slogan = st.text_input("오늘의 구호", "통로는 비우고, 쌓을 땐 낮게!", key="slogan")
    meta = dict(when=st.session_state.when, zone=st.session_state.zone, inspector=st.session_state.inspector,
                crew=st.session_state.crew)
    tbm = tbm_text(meta, top3, owners, dues, slogan)
    st.caption("오른쪽 위 복사 아이콘으로 복사해 단체 대화방에 붙여 넣으세요.")
    st.code(tbm, language=None)

# ------------------------------------------------------------ STEP 4
with tabs[3]:
    st.markdown("#### 법령·조치 근거 Q&A <span class='small'>docs/ 폴더의 법령 발췌·사내 매뉴얼에서만 답합니다 · "
                "문서에 없으면 '근거 문서 없음(확인 필요)'</span>", unsafe_allow_html=True)
    samples = {"💡 통로 조명 기준": "통로 조명은 최소 몇 럭스 이상이어야 해?",
               "📦 적재 쏠림 근거": "화물을 쌓을 때 한쪽으로 치우치지 않게 하라는 근거 조문은?",
               "🧹 랩 조각 조치": "바닥에 스트레치 랩 조각이 떨어져 있으면 어떻게 조치해?",
               "⚠️ 함정: 지게차 통로 폭": "물류창고 안 지게차 통로 폭은 최소 몇 센티미터 이상이어야 해?"}
    st.caption("예시 질문 (누르면 질문 칸에 들어갑니다)")
    sc = st.columns(4)
    for i, (lab, s) in enumerate(samples.items()):
        if sc[i].button(lab, key=f"sample{i}", width='stretch', help=s):
            st.session_state.qa_q = s
    with st.form("qa"):
        q = st.text_input("질문", key="qa_q", placeholder="예: 통로면으로부터 몇 미터 이내에 장애물이 없어야 해?")
        use_llm = st.checkbox("Gemini로 문장 다듬기 (선택 · API 키가 있을 때만)", value=False, disabled=not llm.available())
        go = st.form_submit_button("근거 찾기", type="primary")
    if go and q.strip():
        res = retriever().ask(q.strip())
        if use_llm and res["route"] == "rag":
            alt_ans = llm.rewrite(q, res["evidence"])
            if alt_ans:
                res["answer_llm"] = alt_ans
        st.session_state.qa_hist.insert(0, (q.strip(), res))
    for q0, res in st.session_state.qa_hist[:4]:
        route = {"calc": "위험도 계산", "rag": "문서 검색", "guard": "환각 차단"}.get(res["route"], res["route"])
        st.markdown(f"**Q. {q0}** <span class='pill p-gray'>{route}</span>", unsafe_allow_html=True)
        if NO_EVIDENCE in res["answer"]:
            st.markdown(f"<div class='refuse'>⛔ {res['answer']}</div>", unsafe_allow_html=True)
        else:
            cites = "<br>".join(f"📄 <b>{f}</b> · {a}" for f, a in res["citations"])
            st.markdown(f"<div class='card'>{res.get('answer_llm') or res['answer']}</div>"
                        f"<div class='cite'>근거<br>{cites}</div>", unsafe_allow_html=True)
        with st.expander("검색된 근거 원문 보기"):
            for e in res["evidence"]:
                st.caption(e)
        st.write("")

# ------------------------------------------------------------ STEP 5
with tabs[4]:
    stor, msg = store()
    st.markdown(f"#### 공용 기록 & 관리자 대시보드 <span class='pill p-gray'>저장소: {stor.name}</span>",
                unsafe_allow_html=True)
    st.caption(msg + " · API 키와 서비스 계정 정보는 .env / secrets 파일에서만 읽고 화면에 표시하지 않습니다.")
    a, b, c = st.columns([1.3, 1.3, 1])
    if a.button("오늘 점검 기록 저장", type="primary", width='stretch'):
        bad = [r["no"] for r in rows]
        stor.append(dict(saved_at=dt.datetime.now(KST).isoformat(timespec="seconds"), inspected_at=st.session_state.when,
                         zone=st.session_state.zone, inspector=st.session_state.inspector, crew=st.session_state.crew,
                         n_bad=len(rows), n_high=sum(r["level"] == "높음" for r in rows),
                         max_score=max([r["score"] for r in rows], default=0),
                         top3=" / ".join(f"{r['no']}({r['score']})" for r in top3), bad_items=",".join(bad),
                         tbm_text=tbm, is_demo=False))
        st.success("저장했습니다.")
    if b.button("가상 데모 기록 14일치 넣기", width='stretch',
                help="대시보드 시연용 가상 데이터입니다. is_demo=True 로 표시됩니다."):
        rnd = random.Random(7)
        base = dt.datetime.now(KST).replace(hour=7, minute=50, second=0, microsecond=0)
        prob = {"01": .55, "02": .3, "03": .25, "04": .45, "05": .15, "06": .3, "07": .1, "08": .2, "09": .1, "10": .2}
        batch = []
        for d in range(14, 0, -1):
            for zone in ("가상 물류창고 B동 2층 주통로", "가상 물류창고 A동 1층 출고장"):
                bad = [no for no, pr in prob.items() if rnd.random() < pr]
                sc_ = {no: ITEM_BY_NO[no]["L"] * ITEM_BY_NO[no]["S"] for no in bad}
                order = sorted(bad, key=lambda n: (-sc_[n], -ITEM_BY_NO[n]["S"], n))
                batch.append(dict(saved_at=(base - dt.timedelta(days=d)).isoformat(),
                                 inspected_at=(base - dt.timedelta(days=d)).strftime("%Y-%m-%d %H:%M"), zone=zone,
                                 inspector="관리감독자 " + ("A" if "B동" in zone else "B"), crew=6, n_bad=len(bad),
                                 n_high=sum(v >= 6 for v in sc_.values()), max_score=max(sc_.values(), default=0),
                                 top3=" / ".join(f"{n}({sc_[n]})" for n in order[:3]), bad_items=",".join(bad),
                                 tbm_text="(데모)", is_demo=True))
        stor.append_many(batch)
        st.rerun()
    if c.button("데모 기록 지우기", width='stretch'):
        stor.clear_demo(); st.rerun()

    recs = pd.DataFrame(stor.read_all())
    if recs.empty:
        st.info("아직 저장된 기록이 없습니다. 위에서 오늘 점검을 저장하거나 가상 데모 기록을 넣어 보세요.")
    else:
        recs["date"] = pd.to_datetime(recs["inspected_at"], errors="coerce").dt.date
        for col in ("n_bad", "n_high", "max_score"):
            recs[col] = pd.to_numeric(recs[col], errors="coerce").fillna(0).astype(int)
        if (recs["is_demo"].astype(str) == "True").any():
            st.warning("가상 데모 기록이 포함되어 있습니다 (실제 현장 데이터 아님).")
        zones = ["전체"] + sorted(recs["zone"].unique())
        zsel = st.selectbox("구역", zones)
        view = recs if zsel == "전체" else recs[recs["zone"] == zsel]
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("누적 점검", len(view)); k2.metric("누적 미흡", int(view["n_bad"].sum()))
        k3.metric("높음 발생", int(view["n_high"].sum()))
        k4.metric("최근 점검", str(view["date"].max()))
        cnt = (view["bad_items"].astype(str).str.split(",").explode().loc[lambda s: s != ""].value_counts()
               .rename_axis("no").reset_index(name="미흡 횟수"))
        cnt["항목"] = cnt["no"].map(lambda n: f"{n} {ITEM_BY_NO[n]['text'][:18]}")
        g1, g2 = st.columns(2)
        with g1:
            st.markdown("**반복 미흡 항목 (누적 횟수)**")
            ch = alt.Chart(cnt).mark_bar(cornerRadiusEnd=4).encode(
                x=alt.X("미흡 횟수:Q"), y=alt.Y("항목:N", sort="-x", title=None, axis=alt.Axis(labelLimit=260)),
                color=alt.condition(alt.datum["미흡 횟수"] >= cnt["미흡 횟수"].max() * 0.6, alt.value(RED),
                                    alt.value(YELLOW))).properties(height=300)
            st.altair_chart(ch, width='stretch')
        with g2:
            st.markdown("**날짜별 미흡·높음 건수**")
            daily = view.groupby("date")[["n_bad", "n_high"]].sum().reset_index().melt("date", var_name="구분",
                                                                                         value_name="건수")
            daily["구분"] = daily["구분"].map({"n_bad": "미흡", "n_high": "높음"})
            ch2 = alt.Chart(daily).mark_line(point=True).encode(
                x=alt.X("date:T", title=None, axis=alt.Axis(format="%m/%d")), y="건수:Q",
                color=alt.Color("구분:N", scale=alt.Scale(domain=["미흡", "높음"], range=[YELLOW, RED]))
            ).properties(height=300)
            st.altair_chart(ch2, width='stretch')
        recent = view.sort_values("saved_at").tail(7)
        rep = (recent["bad_items"].astype(str).str.split(",").explode().loc[lambda s: s != ""].value_counts())
        rep = rep[rep >= 3]
        if len(rep):
            st.error("최근 7회 점검 중 3회 이상 반복 미흡: " +
                     ", ".join(f"{n} {ITEM_BY_NO[n]['text']} ({v}회)" for n, v in rep.items()) +
                     " → 근본 개선(적치구역 재배치·표시선 보수 등) 검토")
        st.markdown("**점검 이력**")
        st.dataframe(view.sort_values("saved_at", ascending=False)[
                         ["inspected_at", "zone", "inspector", "n_bad", "n_high", "max_score", "top3", "is_demo"]]
                     .rename(columns={"inspected_at": "점검 일시", "zone": "구역", "inspector": "점검자",
                                      "n_bad": "미흡", "n_high": "높음", "max_score": "최고점", "top3": "TBM 상위3",
                                      "is_demo": "데모"}), width='stretch', hide_index=True, height=260)

st.markdown("<div class='small' style='margin-top:18px'>이 도구는 현장 점검을 돕는 연습용 시제품이며 법률 자문이 아닙니다. "
            "위험도 기준(3×3)은 팀 설정값이고, 법령 발췌본은 국가법령정보센터 원문 대조가 필요합니다.</div>",
            unsafe_allow_html=True)

"""
app.py — Green-Cap | 노후 공공건축물 옥상녹화 폭염 대응 분석 (Streamlit)
실행: streamlit run app.py
"""
from dataclasses import asdict, replace
from datetime import date

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from model import presets as P, weather as W
from model.roof import (Design, summarize, structure, rain_storage, plant_table,
                        roof_layers, u_value, min_depth, cost)

st.set_page_config(page_title="Green-Cap | 옥상녹화 폭염 대응 분석", page_icon="🌿", layout="wide")
RED, GREEN, GRAY = "#d62728", "#2e7d32", "#7f7f7f"
YEARS = list(range(2017, 2027))


# ── 입력값 연동 (연대·시스템·건물 유형을 바꾸면 기본값 자동 변경) ─────────────
def _set(**kv):
    for k, v in kv.items():
        st.session_state[k] = v


def on_decade():
    p = P.DECADES[st.session_state.decade]
    _set(conc=p["conc_mm"], ins=p["ins_mm"])


def on_system():
    s = P.SYSTEMS[st.session_state.system]
    _set(depth=s["default_depth"], unit_cost=s["unit_cost"])


def on_type():
    p = P.BUILDING_TYPES[st.session_state.btype]
    _set(open_h=p["open_h"], close_h=p["close_h"])


for k, v in dict(decade="1990년대 (1987년 기준 80mm)", conc=150, ins=80, system="경량 모듈형", depth=10,
                 btype="어린이집", open_h=7, close_h=19, ran=False,
                 unit_cost=P.SYSTEMS["경량 모듈형"]["unit_cost"]).items():
    st.session_state.setdefault(k, v)

# ── 사이드바 입력 ────────────────────────────────────────────────
with st.sidebar:
    st.header("① 건축물 및 기상 조건")
    st.selectbox("건축물 유형", list(P.BUILDING_TYPES), key="btype", on_change=on_type)
    city = st.selectbox("지역", list(W.CITIES))
    lat, lon = W.CITIES[city]
    st.caption(f"위도 {lat:.4f} · 경도 {lon:.4f}")
    period = st.selectbox("폭염설계일 탐색 기간", [f"최근 10년 ({YEARS[0]}~{YEARS[-1]})"] + [f"{y}년" for y in YEARS[::-1]])
    manual = st.checkbox("분석 날짜 직접 지정", help="끄면 탐색 기간 여름(6~9월) 중 일 최고기온이 가장 높은 날을 자동 선택")
    if manual:
        pick = st.date_input("분석 날짜", date(2024, 8, 1), min_value=date(YEARS[0], 6, 6),
                             max_value=date(YEARS[-1], 9, 30))

    st.header("② 건축물 규모")
    area = st.number_input("지붕 면적 (㎡, 단층)", 50.0, 1000.0, 200.0, 10.0)
    ratio = st.slider("옥상녹화 적용 비율 (%)", 10, 100, 80, 5,
                      help="나머지는 점검로·설비 공간(노출 지붕)으로 계산") / 100

    st.header("③ 기존 지붕 (준공 연대)")
    st.selectbox("준공 연대", list(P.DECADES), key="decade", on_change=on_decade)
    st.caption("근거: " + P.DECADES[st.session_state.decade]["basis"])
    st.select_slider("콘크리트 슬래브 두께 (mm)", P.CONC_OPTIONS, key="conc")
    st.select_slider("단열재 두께 (mm)", P.INS_OPTIONS, key="ins")
    grade = st.selectbox("단열재 등급", list(P.INS_GRADES))

    st.header("④ 옥상녹화 설계")
    st.radio("녹화 시스템", list(P.SYSTEMS), key="system", on_change=on_system, horizontal=True)
    st.slider("토심 (cm)", 5, 40, key="depth")
    plant = st.selectbox("식재", list(P.PLANTS), index=1)
    allow = st.slider("지붕 허용 추가 하중 (kg/㎡)", 100, 300, 150, 10,
                      help="구조 검토값을 입력하세요. 150은 예시값입니다. "
                           "KDS 34 70 46 2.1.4: 허용하중은 건축구조기술사 검토의견·구조검토보고서로 판단")
    pond = st.slider("배수 불량 시 물고임 깊이 (mm)", 0, 50, 0, 5,
                     help="노후 건물은 배수구 막힘·경사 부족으로 물이 고일 수 있습니다 (KDS 34 70 46 1.6.2: "
                          "배수 경사 2% 이하면 정체수 유의). 1 mm = 1 kg/㎡ 하중으로 더합니다. 기본 0.")

    st.header("⑤ 주간 이용 시간")
    st.caption(P.BUILDING_TYPES[st.session_state.btype]["note"])
    st.slider("이용 시작 시각", 5, 12, key="open_h")
    st.slider("이용 종료 시각", 15, 22, key="close_h")

    st.header("⑥ 개략 공사비")
    st.number_input("옥상녹화 단가 (원/㎡)", 50_000, 1_000_000, step=10_000, key="unit_cost",
                    help="녹화 시스템을 바꾸면 기본 단가로 바뀝니다.")
    st.caption("기본값: 서울시 옥상녹화 지원 단가(2012)를 지원율 50%로 나눈 기준단가 — "
               "경량형 18만, 혼합·중량형 21.6만 원/㎡ (물가 미반영). "
               f"참고: 2021 대법원 서관 옥상녹화 약 {P.COST_CASE_2021 / 1e4:.1f}만 원/㎡.")

d = Design(area=area, conc_mm=st.session_state.conc, ins_mm=st.session_state.ins, ins_grade=grade,
           allow_load=allow, system=st.session_state.system, depth_cm=st.session_state.depth, plant=plant,
           ratio=ratio, open_h=st.session_state.open_h, close_h=st.session_state.close_h,
           pond_mm=pond, unit_cost=st.session_state.unit_cost)

# ── 머리말 ──────────────────────────────────────────────────────
st.title("🌿 Green-Cap | 노후 공공건축물 옥상녹화 폭염 대응 분석")
st.caption("어린이집·경로당 등 열취약계층이 낮에 이용하는 단층 노후 건축물에 옥상녹화를 적용했을 때, "
           "가장 더운 날의 지붕 표면온도·실내온도·지붕 열유입량이 어떻게 달라지는지 비교하는 초기 설계용 도구")
st.info("분석 범위: 폭염설계일(가장 더운 날) 하루의 주간 이용시간. 결과는 입력 가정과 단순화 모델에 따른 "
        "상대 비교값이며, 실측값이나 법정 에너지성능평가·구조안전진단 결과가 아닙니다.")


# ── 기상자료: 폭염설계일 ──────────────────────────────────────────
@st.cache_data(ttl=86400, show_spinner="기상자료(여름 시간별 기온·일사) 불러오는 중…")
def load_raw(lat, lon, y0, y1):
    return W.fetch_summers(lat, lon, y0, y1)


st.subheader("기상자료 — 폭염설계일")
y0, y1 = (YEARS[0], YEARS[-1]) if period.startswith("최근") else (int(period[:4]),) * 2
if manual:
    y0, y1 = pick.year, pick.year
try:
    raw = load_raw(lat, lon, y0, y1)
    table = W.daily_table(raw)
    if manual:
        sel = next((r for r in table if r["date"] == pick), None)
        if sel is None:
            st.error("선택한 날짜의 자료가 없습니다. 6월 6일~9월 30일 사이로 골라 주세요.")
            st.stop()
        how = "직접 지정한 날짜"
    else:
        sel = W.hottest_day(raw)
        how = f"{y0}~{y1}년 여름 중 일 최고기온 1위" if y0 != y1 else f"{y0}년 여름 중 일 최고기온 1위"
    wx = W.build_series(raw, sel["date"])
    st.success(f"**{sel['date']:%Y년 %m월 %d일} ({city})** · 최고기온 **{sel['Tmax']:.1f}℃** · "
               f"일평균 {sel['Tmean']:.1f}℃ · 수평면 일사량 {sel['Isum']:.1f} kWh/㎡ — {how}")
    with st.expander("기상자료 보기 (폭염일 상위 5일 · 분석일 시간별 자료)"):
        c1, c2 = st.columns([2, 3])
        top = sorted(table, key=lambda r: -r["Tmax"])[:5]
        c1.dataframe(pd.DataFrame([{"날짜": str(r["date"]), "최고기온(℃)": round(r["Tmax"], 1),
                                    "평균기온(℃)": round(r["Tmean"], 1)} for r in top]),
                     hide_index=True, use_container_width=True)
        last = W.last_day_mask(wx["t"])
        hourly = (wx["h"][last] % 1 == 0)
        c2.dataframe(pd.DataFrame({"시각": wx["h"][last][hourly].astype(int),
                                   "외기온도(℃)": wx["To"][last][hourly].round(1),
                                   "수평면 일사량(W/㎡)": wx["I"][last][hourly].round(0)}),
                     hide_index=True, use_container_width=True, height=250)
        st.caption("자료: Open-Meteo Historical Weather API (ERA5 재분석). 기상청 ASOS 관측값과 같은 자료는 아니며 "
                   "격자 평균이라 관측소 최고기온보다 다소 낮게 나올 수 있습니다.")
except Exception as e:                                       # 인터넷 조회 실패 → 합성 폭염일로 계속
    wx = W.synthetic_day()
    st.warning(f"기상자료 자동 조회에 실패해 합성 폭염일(최고 34.6℃, 맑음)로 계산합니다. ({type(e).__name__})")

if st.button("🌱 옥상녹화 폭염 대응 분석 실행", type="primary"):
    st.session_state.ran = True
if not st.session_state.ran:
    st.stop()


# ── 계산 ────────────────────────────────────────────────────────
@st.cache_data(show_spinner="RC 과도 해석 중…")
def compute(dd: dict, wx_key, _wx):
    dd = Design(**dd)
    return summarize(dd, _wx), plant_table(dd, _wx)


wx_key = (str(wx.get("day")), wx["source"], city)
res, plants = compute(asdict(d), wx_key, wx)
b, g = res["base"], res["green"]
stc, rain, cst = structure(d), rain_storage(d), cost(d)

st.header("분석 결과")
st.caption(f"기존 지붕 U = {res['U_base']:.3f} → 녹화 후 평균 U = {res['U_green']:.3f} W/㎡K · "
           f"이용시간 {d.open_h:02d}~{d.close_h:02d}시 · 기상자료: {wx['source']}")

pond_txt = f", 물고임 {pond} mm 포함" if pond else ""
if stc["ok"]:
    st.success(f"허용하중 이내 — 포화 하중 {stc['load']:.0f} kg/㎡{pond_txt} "
               f"(허용 {allow} kg/㎡, 여유 {stc['margin']:.0f} kg/㎡). "
               "KDS 34 70 46 기준(포화 토양 + 배수판 저장수)으로 계산한 1차 검토이며, 구조안전 판정은 아닙니다.")
else:
    st.error(f"⚠️ 허용하중 초과! 경량 인공토양으로 바꾸거나 토심을 줄이세요. "
             f"(포화 하중 {stc['load']:.0f} kg/㎡{pond_txt} > 허용 {allow} kg/㎡)")
need = min_depth(d, plant)
if d.depth_cm < need:
    st.warning(f"조경기준 최소 토심 미달: {plant}은(는) 최소 {need} cm가 필요합니다.")

c = st.columns(4)
c[0].metric("평균 지붕 표면온도 차이", f"{res['surf_avg_b'] - res['surf_avg_g']:.2f} ℃",
            f"{res['surf_avg_b']:.1f} → {res['surf_avg_g']:.1f} ℃", delta_color="off")
c[1].metric("평균 실내온도 차이", f"{res['Ti_avg_b'] - res['Ti_avg_g']:.2f} ℃",
            f"{res['Ti_avg_b']:.1f} → {res['Ti_avg_g']:.1f} ℃ (냉방 없음)", delta_color="off")
c[2].metric("최고 실내온도 차이", f"{res['Ti_max_b'] - res['Ti_max_g']:.2f} ℃",
            f"{res['Ti_max_b']:.1f} → {res['Ti_max_g']:.1f} ℃", delta_color="off")
c[3].metric("지붕 열유입량 차이", f"{res['q_kwh_b'] - res['q_kwh_g']:.2f} kWh",
            f"{res['q_kwh_b']:.1f} → {res['q_kwh_g']:.1f} kWh/일 "
            f"(−{(1 - res['q_kwh_g'] / max(res['q_kwh_b'], 1e-9)) * 100:.0f}%)", delta_color="off")
c = st.columns(5)
c[0].metric("지붕 표면 최고온도", f"{res['surf_max_g']:.1f} ℃", f"기존 {res['surf_max_b']:.1f} ℃", delta_color="off")
c[1].metric("냉방 에너지 (26℃ 유지)", f"{res['cool_kwh_g']:.0f} kWh/일", f"기존 {res['cool_kwh_b']:.0f} kWh/일",
            delta_color="off")
c[2].metric("녹화 자리 포화 하중", f"{stc['load']:.0f} kg/㎡", f"허용 {allow} kg/㎡", delta_color="off")
c[3].metric("1회 강우 빗물 저류", f"{rain['ton']:.1f} 톤", f"{rain['mm']:.0f} mm 강우까지 흡수", delta_color="off")
c[4].metric("개략 공사비", f"{cst['won'] / 1e4:,.0f} 만원",
            f"녹화 {cst['area']:.0f}㎡ × {d.unit_cost / 1e4:.1f}만원/㎡", delta_color="off")


def day_fig(series, ytitle, title, extra=None):
    fig = go.Figure()
    for name, y, color, dash in series:
        fig.add_trace(go.Scatter(x=b["h"], y=y, name=name, line=dict(color=color, dash=dash, width=2.5)))
    if extra:
        extra(fig)
    fig.add_vrect(x0=d.open_h, x1=d.close_h, fillcolor=GREEN, opacity=0.07, line_width=0,
                  annotation_text="주간 이용시간", annotation_position="top left")
    fig.update_layout(title=title, xaxis_title="시각 (시)", yaxis_title=ytitle, height=430,
                      legend=dict(orientation="h", y=-0.22), margin=dict(t=50))
    fig.update_xaxes(range=[0, 24], dtick=2)
    return fig


tabs = st.tabs(["실내온도", "지붕 표면온도", "지붕 열유입량", "준공 연대별 비교", "지붕 단면·식재 판정", "시간별 데이터"])
with tabs[0]:
    st.plotly_chart(day_fig([("기존 지붕 실내온도", b["Ti"], RED, "solid"),
                             ("옥상녹화 실내온도", g["Ti"], GREEN, "solid"),
                             ("외기온도", b["To"], GRAY, "dot")],
                            "온도 (℃)", "폭염일 실내온도 (냉방을 하지 않을 때)"), use_container_width=True)
with tabs[1]:
    st.plotly_chart(day_fig([("기존 지붕 표면(방수층)", b["surface"], RED, "solid"),
                             ("녹화 지붕 표면", g["surface"], GREEN, "solid"),
                             ("외기온도", b["To"], GRAY, "dot")],
                            "온도 (℃)", "폭염일 지붕 표면온도"), use_container_width=True)
with tabs[2]:
    st.plotly_chart(day_fig([("기존 지붕", b["q_roof"], RED, "solid"),
                             ("옥상녹화", g["q_roof"], GREEN, "solid")],
                            "지붕 열유입량 (W/㎡)", "지붕을 통해 실내로 들어오는 열 (이용시간 실내 26℃ 유지 기준)",
                            extra=lambda f: f.add_hline(y=0, line_color="black", line_width=1)),
                    use_container_width=True)
    st.caption("양수(+)는 지붕에서 실내로 열이 들어오는 것, 음수(−)는 실내에서 지붕으로 열이 빠져나가는 것입니다.")
with tabs[3]:
    st.markdown("같은 옥상녹화 설계를 **준공 연대별 기존 지붕**에 적용했을 때 이용시간 지붕 열유입량 비교")

    @st.cache_data(show_spinner="연대별 계산 중…")
    def by_decade(dd: dict, wx_key, _wx):
        rows = []
        for name, p in P.DECADES.items():
            r = summarize(replace(Design(**dd), conc_mm=p["conc_mm"], ins_mm=p["ins_mm"]), _wx)
            rows.append(dict(연대=name.split(" (")[0], 기존=r["q_kwh_b"], 녹화=r["q_kwh_g"],
                             실내최고저감=r["Ti_max_b"] - r["Ti_max_g"]))
        return rows

    rows = by_decade(asdict(d), wx_key, wx)
    fig = go.Figure([go.Bar(name="기존 지붕", x=[r["연대"] for r in rows], y=[r["기존"] for r in rows], marker_color=RED),
                     go.Bar(name="옥상녹화", x=[r["연대"] for r in rows], y=[r["녹화"] for r in rows], marker_color=GREEN)])
    fig.update_layout(barmode="group", yaxis_title="이용시간 지붕 열유입량 (kWh/일)", height=400,
                      legend=dict(orientation="h", y=-0.15))
    st.plotly_chart(fig, use_container_width=True)
    st.dataframe(pd.DataFrame([{"준공 연대": r["연대"], "기존(kWh/일)": round(r["기존"], 1),
                                "녹화(kWh/일)": round(r["녹화"], 1),
                                "열유입 감소율(%)": round((1 - r["녹화"] / max(r["기존"], 1e-9)) * 100),
                                "실내 최고온도 저감(℃)": round(r["실내최고저감"], 1)} for r in rows]),
                 hide_index=True, use_container_width=True)
    st.caption("단열이 약한 오래된 건물일수록 옥상녹화의 효과가 커집니다 → 1980~90년대 노후 공공건축물이 우선 대상.")
with tabs[4]:
    c1, c2 = st.columns(2)
    for col, green, label in ((c1, False, "기존 지붕"), (c2, True, "녹화 지붕 (녹화된 부분)")):
        rows = roof_layers(d, green)
        col.markdown(f"**{label} — U = {u_value(d, green):.3f} W/㎡K**")
        col.dataframe(pd.DataFrame([{"층": n, "두께(mm)": "" if t is None else round(t * 1000),
                                     "열전도율 λ(W/mK)": "" if l is None else round(l, 3),
                                     "열저항 R(㎡K/W)": round(r, 3)} for n, t, l, r in rows]),
                      hide_index=True, use_container_width=True)
    st.caption("R = 두께/λ, U = 1/ΣR (정적 전도). 젖은 토양은 여름 수분 상태(포화의 50%) 기준입니다.")
    st.markdown("**녹화 자리 1㎡ 하중 구성** (KDS 34 70 46 1.6.3: 포화 토양 + 저수형 배수판 저장수)")
    c1, c2 = st.columns([3, 2])
    c1.dataframe(pd.DataFrame([{"항목": k, "하중(kg/㎡)": round(v, 1)} for k, v in stc["parts"].items()]
                              + [{"항목": "합계", "하중(kg/㎡)": round(stc["load"], 1)}]),
                 hide_index=True, use_container_width=True)
    c2.dataframe(pd.DataFrame([{"KDS 유형 (2.1.3)": k, "고정하중(kgf/㎡)": v} for k, v in P.KDS_TYPE_LOAD.items()]),
                 hide_index=True, use_container_width=True)
    c2.caption("유형별 기준값은 비교용이며, 실제 허용하중은 구조검토로 확인해야 합니다 (KDS 34 70 46 2.1.4).")
    st.markdown("**식재 3종 가능 여부** (현재 시스템·토심·허용 하중 기준)")
    st.dataframe(pd.DataFrame(plants), hide_index=True, use_container_width=True)
    st.caption("최소 토심: 조경기준 / KDS 34 70 46 표 4.2-1 (세덤류·잔디 10cm 내외, 관목류 20cm 이상, 대관목류 30cm 이상)")
with tabs[5]:
    df = pd.DataFrame({"시각": b["h"].round(2), "외기온도(℃)": b["To"].round(1), "수평면 일사(W/㎡)": b["I"].round(0),
                       "기존 실내(℃)": b["Ti"].round(2), "녹화 실내(℃)": g["Ti"].round(2),
                       "기존 지붕표면(℃)": b["surface"].round(1), "녹화 지붕표면(℃)": g["surface"].round(1),
                       "기존 열유입(W/㎡)": b["q_roof"].round(2), "녹화 열유입(W/㎡)": g["q_roof"].round(2)})
    st.dataframe(df, hide_index=True, use_container_width=True, height=360)
    st.download_button("전체 시간별 분석자료 CSV 다운로드", df.to_csv(index=False).encode("utf-8-sig"),
                       "greencap_result.csv", "text/csv")

with st.container(border=True):
    st.markdown("**결과 해석 시 유의사항**")
    st.markdown(f"""
- 녹화 면적은 **{d.area * d.ratio:.0f}㎡**({d.ratio * 100:.0f}%)이고, 폭염일 이용시간 평균 지붕 표면온도는
  **{res['surf_avg_b'] - res['surf_avg_g']:.1f}℃**, 지붕 열유입량은 **{(1 - res['q_kwh_g'] / max(res['q_kwh_b'], 1e-9)) * 100:.0f}%** 줄었습니다.
- 녹화층 효과는 증발산 비율(실측 표면온도로 보정)과 젖은 토양의 열저항·열용량으로 반영했습니다. 실제 효과는 식생 상태, 수분, 관수, 시공 상태에 따라 달라집니다.
- 지붕 외 벽·창·바닥·내부발열은 모든 경우 같은 가정값이므로, 결과 차이는 지붕에서만 생깁니다.
- 결과는 설계안 간 **상대 비교용**이며, 이용자의 건강 위험이나 구조 안전을 판정하는 진단값이 아닙니다.
- 하중은 계획 단계의 1차 검토입니다. 허용하중은 건축구조기술사 검토의견 또는 구조검토보고서로 확인하고,
  기존 방수층 상태·배수 경사도 함께 점검해야 합니다 (KDS 34 70 46 1.6.2, 1.6.4, 2.1.4).
- 개략 공사비는 녹화면적 × 단가이며 방수층 보수, 구조보강, 양중, 설계·감리, 부가세는 포함하지 않습니다.
  기본 단가는 2012년 서울시 지원 기준이라 현재 공사비보다 낮을 수 있습니다.
""")

with st.expander("계산식 및 수업자료 연계"):
    st.markdown("""
**수업 연계 ① 정적 전도 — 02 정적 전도·대류 (Lecture_02)**
- 층별 열저항 `R = d / λ`, 전체 `R_total = Rsi + ΣR + Rso`, 열관류율 `U = 1 / R_total`
- 준공 연대별 단열 기준(1980·1987·2001·2013)으로 기존 지붕 단면을 만들고, 녹화층(배수판 + 젖은 토양)을 더한 U를 비교

**수업 연계 ② 동적 전도 — 05 Transient Conduction (1R1C → 3R2C)**
- 노드: 실내 · 콘크리트 슬래브 · (녹화 시) 젖은 토양 → `(C/Δt + K)·Tⁿ⁺¹ = C/Δt·Tⁿ + b` 를 `numpy.linalg.solve` 로 10분마다 풂
- 외부 경계: 상당외기온도 `Tsa = To + α·I/h_o − 3.9`, 녹화면은 `(1−ρ)·I·(1−f_ET)` 로 증발산 반영
- 이용시간 실내 26℃ 유지 시 필요한 냉방 열량을 역산 (Lecture_1012 `solve_given_T1` 방식)
- 지붕 열유입량 `q = (T_slab − T_i) / (Rsi + R_slab/2)`

**검증**: 합성 폭염일(34.6℃) 15시 표면온도 모델 58.0 / 39.7 / 38.0℃ ↔ 실측 콘크리트 57.5 / 돌나물 40.1 / 잔디 38.3℃ (김세창·박봉주, 2013)

**하중 근거 — KDS 34 70 46 옥상녹화 설계기준 (국가건설기준센터)**
- 1.6.3(2) 토양층은 포화상태 중량을 적용하고, 저수용 배수판은 저장된 물의 하중을 추가
  → 포화 하중 = (건조밀도 + 포화함수율×1000)×토심 + 식생 + 배수판 저장수 + 트레이 (+ 물고임)
- 1.6.2 배수 경사 2% 이상 (이하면 정체수 유의) → 노후 건물 배수 불량 대비 물고임 깊이 선택 입력 (1 mm = 1 kg/㎡)
- 2.1.3 유형별 고정하중: 경량형 120 내외 · 혼합형 200 내외 · 중량형 300 이상 kgf/㎡
- 2.1.4 허용하중은 건축구조기술사 검토의견 또는 구조검토보고서로 판단

**공사비 근거**
- 서울시 옥상녹화 지원사업(2012): 설계·공사비 50% 지원, 경량형 9만·혼합·중량형 10.8만 원/㎡
  → 기준단가 경량형 18만, 혼합·중량형 21.6만 원/㎡ (물가 미반영)
- 참고 사례: 대법원 서관 옥상녹화(2021) 2,200㎡, 총 7.35억 원 → 약 33.4만 원/㎡ (수목 포함 이용형)

**한계**: 하루(폭염일) 해석이며 연간 에너지가 아님 · 토양 수분은 고정값(관수·건조 변화 미반영) ·
관목 증발산 계수는 실측 없는 추정값 · 구조안전진단을 대체하지 않음
""")
st.caption("기상자료 자동조회: Open-Meteo Historical Weather API (ERA5) · 단열 기준: 건축법시행규칙·건축물의 에너지절약설계기준 연혁 · "
           "하중: KDS 34 70 46 옥상녹화 설계기준 · 공사비: 서울시 옥상녹화 지원사업 안내(2012), 대법원 옥상녹화 보도(2021)")

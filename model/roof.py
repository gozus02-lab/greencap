"""
roof.py — Green-Cap 계산 엔진: 지붕 구성 → RC 네트워크 → 폭염일 결과 지표

계산 순서
  1) 지붕 층별 열저항 R = d/λ, 열관류율 U = 1/ΣR          ★ 수업 연계 1: 정적 전도 (Lecture_02)
  2) 상당외기온도 Tsa (일사·하늘복사·증발산 반영)
  3) RC 네트워크로 폭염일 하루를 과도 해석                  ★ 수업 연계 2: 동적 전도 (rc.py)
     → 실내온도, 지붕 표면온도, 지붕 열유입량
  4) 포화 하중, 빗물 저류 가능량, 식재 가능 여부
"""
from dataclasses import dataclass, replace
import numpy as np

from . import presets as P, weather as W
from .rc import Network, simulate

RHO_W, C_W = 1000.0, 4186.0


@dataclass
class Design:
    area: float = 200.0                         # 지붕(=바닥) 면적 [m²], 단층
    conc_mm: float = 150                        # 기존 슬래브 두께 [mm]
    ins_mm: float = 80                          # 기존 단열재 두께 [mm]
    ins_grade: str = "나등급 (비드법 1종·EPS, λ 0.040)"
    allow_load: float = 150.0                   # 지붕 허용 추가 하중 [kg/m²]
    system: str = "경량 모듈형"
    depth_cm: float = 10.0                      # 토심 [cm]
    plant: str = "한국잔디"
    ratio: float = 0.8                          # 녹화 비율 [-]
    open_h: int = 7                             # 이용 시작 [시]
    close_h: int = 19                           # 이용 종료 [시]
    pond_mm: float = 0.0                        # 배수 불량 시 물고임 깊이 [mm] (1 mm = 1 kg/㎡)
    unit_cost: float = 180_000                  # 개략 공사비 단가 [원/㎡]


# ── 1. 정적 전도: 층별 열저항과 열관류율 ───────────────────────────
def soil_props(d: Design):
    soil = P.SOILS[P.SYSTEMS[d.system]["soil"]]
    depth = d.depth_cm / 100
    s = P.MOISTURE_SUMMER
    theta = s * soil["theta_sat"]
    lam = soil["lam_dry"] + (soil["lam_sat"] - soil["lam_dry"]) * s            # 젖을수록 열전도율 ↑
    c = depth * (soil["rho_dry"] * soil["c_dry"] + theta * RHO_W * C_W)          # 젖을수록 열용량 ↑ [J/m²K]
    return dict(depth=depth, lam=lam, R=depth / lam, C=c)


def roof_layers(d: Design, green: bool):
    """[(층 이름, 두께 m, 열전도율 W/mK, 열저항 m²K/W)] — 실내 → 실외 순서."""
    lam_ins = P.INS_GRADES[d.ins_grade]
    rows = [("실내 표면 열저항 Rsi", None, None, P.R_SI),
            ("콘크리트 슬래브", d.conc_mm / 1000, P.LAM_CONC, d.conc_mm / 1000 / P.LAM_CONC)]
    if d.ins_mm > 0:
        rows.append(("기존 단열재", d.ins_mm / 1000, lam_ins, d.ins_mm / 1000 / lam_ins))
    if green:
        S = soil_props(d)
        rows += [("배수판·필터층", None, None, P.R_DRAIN),
                 ("젖은 토양 (여름)", S["depth"], S["lam"], S["R"])]
    rows.append(("외기 표면 열저항 Rso", None, None, P.R_SO))
    return rows


def u_value(d: Design, green: bool):
    return 1 / sum(r[3] for r in roof_layers(d, green))


# ── 2. 상당외기온도 ─────────────────────────────────────────────
def sol_air(To, I, plant=None):
    """Tsa = To + (흡수 일사 − 증발산 잠열)/h_o − 하늘복사 보정."""
    if plant is None:                                            # 노출 콘크리트·방수층
        absorbed = P.ALPHA_BARE * I
    else:                                                        # 녹화 표면
        absorbed = (1 - plant["albedo"]) * I * (1 - plant["f_et"])
    return To + absorbed / P.H_O - P.DT_SKY


# ── 3. 동적 전도: 폭염일 RC 해석 ────────────────────────────────
def run(d: Design, wx: dict, green: bool):
    t, h, To, I = wx["t"], wx["h"], wx["To"], wx["I"]
    B, A = P.BUILDING, d.area
    R_se = 1 / P.H_O
    R_slab = d.conc_mm / 1000 / P.LAM_CONC
    R_ins = d.ins_mm / 1000 / P.INS_GRADES[d.ins_grade]
    S = soil_props(d)
    g = d.ratio if green else 0.0
    A_g, A_b = A * g, A * (1 - g)

    # 지붕 외 외피 (모든 경우 동일): 정사각형 단층 평면 가정
    side = np.sqrt(A)
    A_wall = 4 * side * B["height"]
    A_win = A_wall * B["wwr"]
    H_rest = ((A_wall - A_win) * B["U_wall"] + A_win * B["U_win"]
              + 1.2 * 1000 * B["infil_ach"] * A * B["height"] / 3600)

    Tsa_b = sol_air(To, I)
    Tsa_g = sol_air(To, I, P.PLANTS[d.plant])

    # 노드: 0 실내, 1 슬래브, 2 젖은 토양(녹화 시)
    caps = [B["c_in"] * A, P.RHOC_CONC * d.conc_mm / 1000 * A] + ([S["C"] * A_g] if A_g > 0 else [])
    net = Network(caps)
    net.link_boundary(0, H_rest, To)                                       # 실내 ↔ 외기 (벽·창·틈새)
    net.link_boundary(0, B["U_floor"] * A, np.full_like(To, W.T_soil(1.0, wx["doy"])))  # 실내 ↔ 지중
    H_ceil = A / (P.R_SI + R_slab / 2)
    net.link(0, 1, H_ceil)                                                 # 실내 ↔ 슬래브
    R_b_out = R_slab / 2 + R_ins + R_se
    if A_b > 0:
        net.link_boundary(1, A_b / R_b_out, Tsa_b)                         # 슬래브 ↔ 노출부 Tsa
    R_s_m = R_slab / 2 + R_ins + P.R_DRAIN + S["R"] / 2
    if A_g > 0:
        net.link(1, 2, A_g / R_s_m)                                        # 슬래브 ↔ 토양
        net.link_boundary(2, A_g / (S["R"] / 2 + R_se), Tsa_g)             # 토양 ↔ 녹화면 Tsa

    occ = (h >= d.open_h) & (h < d.close_h)
    gains = occ * B["gain_occ"] * A + B["shgc_eff"] * A_win * I

    T_free, _ = simulate(net, W.DT, gains)                                       # 냉방 없음
    T_ctl, Phi = simulate(net, W.DT, gains, occ, T_high=B["T_cool"])             # 이용시간 26°C 냉방

    Ti, Ts = T_free[:, 0], T_free[:, 1]
    # 지붕 → 실내 열유입 [W/m²] (+ 유입): 이용시간 실내 26°C 유지 조건 (냉방부하 계산과 같은 기준)
    q_roof = (T_ctl[:, 1] - T_ctl[:, 0]) / (P.R_SI + R_slab / 2)
    surf_b = Tsa_b - (Tsa_b - Ts) / R_b_out * R_se             # 노출 지붕 표면(방수층) 온도
    if A_g > 0:
        Tsoil = T_free[:, 2]
        surf_g = Tsa_g - (Tsa_g - Tsoil) / (S["R"] / 2 + R_se) * R_se
    else:
        surf_g = surf_b

    last = W.last_day_mask(t)
    return dict(h=h[last], To=To[last], I=I[last], occ=occ[last], Ti=Ti[last],
                surface=(surf_g if green else surf_b)[last], q_roof=q_roof[last],
                cool_W=-np.minimum(Phi, 0)[last])


# ── 4. 결과 지표 ───────────────────────────────────────────────
def summarize(d: Design, wx: dict):
    """기존 지붕 vs 옥상녹화 비교 지표. 평균은 이용시간 기준."""
    b, g = run(d, wx, False), run(d, wx, True)
    occ = b["occ"]
    kwh = W.DT / 3.6e6
    out = dict(base=b, green=g, U_base=u_value(d, False),
               U_green=d.ratio * u_value(d, True) + (1 - d.ratio) * u_value(d, False))
    for k, r in (("b", b), ("g", g)):
        out[f"surf_avg_{k}"] = r["surface"][occ].mean()
        out[f"surf_max_{k}"] = r["surface"].max()
        out[f"Ti_avg_{k}"] = r["Ti"][occ].mean()
        out[f"Ti_max_{k}"] = r["Ti"][occ].max()
        out[f"Ti_max_h_{k}"] = r["h"][occ][np.argmax(r["Ti"][occ])]
        out[f"q_kwh_{k}"] = np.clip(r["q_roof"][occ], 0, None).sum() * d.area * kwh   # 이용시간 지붕 열유입
        out[f"cool_kwh_{k}"] = r["cool_W"].sum() * kwh
    return out


# ── 5. 하중·빗물 ───────────────────────────────────────────────
def structure(d: Design):
    """녹화된 자리 1 m² 위의 최대 포화 하중 (장마철 흙과 배수판이 물로 꽉 찬 상태).
    구조 검토는 면적 평균이 아니라 '녹화가 올라간 자리'의 하중으로 판단.
    KDS 34 70 46 1.6.3(2): 토양층은 포화상태 중량 + 저수용 배수판의 저장수 하중을 더함.
    여기에 노후 건물 배수 불량 시나리오로 물고임 하중(1 mm = 1 kg/㎡)을 선택적으로 더함."""
    soil = P.SOILS[P.SYSTEMS[d.system]["soil"]]
    parts = {
        "포화 토양": (soil["rho_dry"] + soil["theta_sat"] * RHO_W) * d.depth_cm / 100,
        "식생": P.PLANTS[d.plant]["load"],
        "저수형 배수판 저장수": P.BOARD_WATER,
        "모듈 트레이": P.SYSTEMS[d.system]["tray_kg"],
        "배수 불량 물고임": d.pond_mm,
    }
    w = sum(parts.values())
    return dict(load=w, ok=w <= d.allow_load, margin=d.allow_load - w, parts=parts)


def cost(d: Design):
    """개략 공사비 = 녹화면적 × 단가. 방수층 보수·구조보강·양중·설계감리비는 제외."""
    area_g = d.area * d.ratio
    return dict(area=area_g, won=area_g * d.unit_cost)


def rain_storage(d: Design):
    """1회 강우 때 녹화층이 붙잡아 둘 수 있는 빗물량 (여름 평소 수분 상태에서 출발)."""
    soil = P.SOILS[P.SYSTEMS[d.system]["soil"]]
    mm = soil["theta_sat"] * (1 - P.MOISTURE_SUMMER) * d.depth_cm * 10 + P.BOARD_WATER
    return dict(mm=mm, ton=mm / 1000 * d.area * d.ratio)


def min_depth(d: Design, plant: str):
    pl = P.PLANTS[plant]
    return pl["min_depth_nat"] if P.SYSTEMS[d.system]["soil"] == "일반 토양" else pl["min_depth_art"]


# ── 6. 식물 3종 가능 여부 ───────────────────────────────────────
def plant_table(d: Design, wx: dict):
    rows = []
    for name, pl in P.PLANTS.items():
        dd = replace(d, plant=name)
        st, r = structure(dd), summarize(dd, wx)
        need = min_depth(dd, name)
        verdict = (f"불가 (조경기준 최소 토심 {need}cm 미달)" if d.depth_cm < need
                   else "불가 (구조 하중 초과)" if not st["ok"] else "가능")
        rows.append({"식재": name, "최소 토심(cm)": need, "포화 하중(kg/m²)": round(float(st["load"])),
                     "지붕 표면 최고(°C)": round(float(r["surf_max_g"]), 1),
                     "실내 최고 저감(°C)": round(float(r["Ti_max_b"] - r["Ti_max_g"]), 1),
                     "판정": verdict, "비고": pl["note"]})
    return rows

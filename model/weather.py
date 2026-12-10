"""
weather.py — 폭염설계일 기상자료: 실제 관측 기반 재분석자료에서 '가장 더운 날'을 찾아 시계열로 만듭니다.

자료: Open-Meteo Historical Weather API (ERA5 재분석, 시간별 기온·수평면 일사)
      ※ 기상청 ASOS 관측값 그 자체는 아니며, 위성·관측을 결합한 격자 재분석값입니다.

수업 연계: 05_exer1_1123.ipynb 에서 실측 기온(Te)·일사(Isol) 시계열을 1R1C에 넣었던 것과 같은 형태
          (시각, 외기온도, 수평면 일사)를 만듭니다.
"""
import json
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

import numpy as np

DT = 600          # 계산 시간 간격 [s] (10분)
SPINUP_DAYS = 5   # 폭염일 앞 5일의 실제 기상으로 먼저 계산 → 초기값 영향 제거 (warm-up)

CITIES = {
    "서울": (37.5665, 126.9780), "인천": (37.4563, 126.7052), "수원": (37.2636, 127.0286),
    "춘천": (37.8813, 127.7298), "강릉": (37.7519, 128.8761), "대전": (36.3504, 127.3845),
    "청주": (36.6424, 127.4890), "전주": (35.8242, 127.1480), "광주": (35.1595, 126.8526),
    "대구": (35.8714, 128.6014), "울산": (35.5384, 129.3114), "부산": (35.1796, 129.0756),
    "목포": (34.8118, 126.3922), "제주": (33.4996, 126.5312),
}

API = "https://archive-api.open-meteo.com/v1/archive"


def fetch_summers(lat, lon, first_year, last_year, timeout=30):
    """first_year~last_year 여름(6~9월) 시간별 기온·일사를 한 번에 받아 옵니다."""
    q = urllib.parse.urlencode(dict(
        latitude=lat, longitude=lon,
        start_date=f"{first_year}-06-01", end_date=f"{last_year}-09-30",
        hourly="temperature_2m,shortwave_radiation", timezone="Asia/Seoul"))
    with urllib.request.urlopen(f"{API}?{q}", timeout=timeout) as r:
        js = json.load(r)
    t = np.array([datetime.fromisoformat(s) for s in js["hourly"]["time"]])
    To = np.array(js["hourly"]["temperature_2m"], dtype=float)
    I = np.array(js["hourly"]["shortwave_radiation"], dtype=float)
    keep = np.array([6 <= x.month <= 9 for x in t]) & ~np.isnan(To) & ~np.isnan(I)
    return dict(time=t[keep], To=To[keep], I=I[keep])


def daily_table(raw):
    """날짜별 최고·평균기온, 일사량 합계."""
    days = np.array([x.date() for x in raw["time"]])
    out = []
    for d in np.unique(days):
        m = days == d
        if m.sum() < 24:
            continue
        out.append(dict(date=d, Tmax=raw["To"][m].max(), Tmean=raw["To"][m].mean(),
                        Isum=raw["I"][m].sum() / 1000))          # kWh/m²
    return out


def hottest_day(raw):
    """일 최고기온이 가장 높은 날 (같으면 평균기온이 높은 날). 앞 5일 자료가 있어야 함."""
    table = [r for r in daily_table(raw) if r["date"].month > 6 or r["date"].day > SPINUP_DAYS]
    return max(table, key=lambda r: (round(r["Tmax"], 1), r["Tmean"]))


def build_series(raw, day: date):
    """폭염일과 앞 5일을 10분 간격 시계열로 변환.
    일사는 '직전 1시간 평균'으로 제공되므로 30분 앞당겨 보간."""
    start = datetime.combine(day - timedelta(days=SPINUP_DAYS), datetime.min.time())
    end = start + timedelta(days=SPINUP_DAYS + 1)
    m = (raw["time"] >= start) & (raw["time"] < end)
    th = np.array([(x - start).total_seconds() for x in raw["time"][m]])
    t = np.arange(0, (SPINUP_DAYS + 1) * 86400, DT)
    To = np.interp(t, th, raw["To"][m])
    I = np.clip(np.interp(t, th - 1800, raw["I"][m]), 0, None)
    return dict(t=t, h=(t / 3600) % 24, To=To, I=I, day=day,
                doy=day.timetuple().tm_yday, source="Open-Meteo 과거 재분석자료(ERA5)")


def synthetic_day(T_max=34.6, swing=8.0, I_max=850.0, sunrise=5.3, sunset=19.8):
    """인터넷 조회가 안 될 때 쓰는 합성 폭염일 (김세창·박봉주 2013 측정일 최고기온 34.6°C).
    기온: 15시 최고 코사인 곡선, 일사: 맑은 날 사인 곡선."""
    t = np.arange(0, (SPINUP_DAYS + 1) * 86400, DT)
    h = (t / 3600) % 24
    To = T_max - swing / 2 + swing / 2 * np.cos(2 * np.pi * (h - 15) / 24)
    I = np.where((h > sunrise) & (h < sunset), I_max * np.sin(np.pi * (h - sunrise) / (sunset - sunrise)), 0.0)
    return dict(t=t, h=h, To=To, I=np.clip(I, 0, None), day=None, doy=215,
                source=f"합성 폭염일 (최고 {T_max:.1f}°C, 맑음)")


def T_soil(z, day, Tm=12.5, As=13.5, alpha=0.05, t0=25):
    """지중온도 [°C] — Lecture03_1026.ipynb 의 서울 지중온도 식. 바닥 경계온도로 사용 (z=1 m)."""
    damp = np.exp(-z * np.sqrt(np.pi / (365 * alpha)))
    lag = 0.5 * z * np.sqrt(365 / (np.pi * alpha))
    return Tm - As * damp * np.cos(2 * np.pi / 365 * (day - t0 - lag))


def last_day_mask(t):
    return t >= SPINUP_DAYS * 86400

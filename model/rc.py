"""
rc.py — RC(열저항-열용량) 네트워크 과도 해석   ★ 수업 연계 1: 동적 전도 ★

수업 노트북과의 관계
- 05_exer1_1123.ipynb (1R1C)  : ti[t] = (C/dt·ti[t-1] + te[t]/R + Φ) / (C/dt + 1/R)
- 3R2C.ipynb (run_3r2c)       : (C/dt + K)·T_new = C/dt·T_old + b  →  np.linalg.solve(A, r)
- Lecture_1012.ipynb          : 여러 실의 열평형을 행렬 Ax = b 로 풀기, 설정온도를 주고 필요 열량 Φ 역산(solve_given_T1)
- transient_2R2C.ipynb        : 외단열 vs 내단열처럼 '축열체가 어디 있느냐'에 따라 실내 온도 반응이 달라짐

이 파일은 위 내용을 '노드 개수와 상관없이' 쓸 수 있게 일반화한 것입니다.
  기존 지붕 : 실내 + 슬래브              → 2개 노드 (3R2C 형태)
  녹화 지붕 : 실내 + 슬래브 + 젖은 토양   → 3개 노드 (흙이 바깥쪽 축열체로 추가됨)
"""
import numpy as np


class Network:
    """노드(열용량 C)와 연결(열컨덕턴스 H=1/R)로 이루어진 열 네트워크."""

    def __init__(self, capacities):
        self.C = np.asarray(capacities, dtype=float)      # [J/K]
        n = len(self.C)
        self.K = np.zeros((n, n))                          # 컨덕턴스 행렬 [W/K]
        self.boundaries = []                               # (노드, H, 경계온도 시계열)

    def link(self, i, j, H):
        """노드 i–j 사이 열컨덕턴스 H [W/K] 추가 (노트북의 R1, R2 연결과 같음)."""
        self.K[i, i] += H
        self.K[j, j] += H
        self.K[i, j] -= H
        self.K[j, i] -= H

    def link_boundary(self, i, H, T_series):
        """노드 i 와 외부 경계온도(외기 To 또는 상당외기온도 Tsa) 사이 연결."""
        self.K[i, i] += H
        self.boundaries.append((i, H, np.asarray(T_series, dtype=float)))


def simulate(net: Network, dt, gains, occupied=None, T_low=None, T_high=None, T0=None):
    """암시적 오일러 시간 적분 (3R2C.ipynb 의 run_3r2c 와 같은 방식).

    gains    : 실내 노드(0번)에 들어가는 내부·일사 취득열 [W] 시계열
    occupied : 운영시간 마스크. 이 시간에 실내온도가 T_low~T_high 를 벗어나면
               실내온도를 설정값에 고정하고 필요한 냉난방 열량 Φ 를 역산 (Lecture_1012 solve_given_T1 방식)
    반환     : T (시간×노드) [°C], Phi (시간) [W, +난방 / -냉방]
    """
    n, N = len(net.C), len(gains)
    A = np.diag(net.C / dt) + net.K

    # 경계 조건 항 b(t) 를 미리 계산
    b = np.zeros((N, n))
    b[:, 0] += gains
    for i, H, Ts in net.boundaries:
        b[:, i] += H * Ts

    # 초기 온도: 첫 시각의 외기온도 (warm-up 기간 동안 영향이 사라짐)
    T = np.full(n, net.boundaries[0][2][0] if T0 is None else T0, dtype=float)
    out, Phi = np.zeros((N, n)), np.zeros(N)

    for k in range(N):
        r = net.C / dt * T + b[k]
        T_new = np.linalg.solve(A, r)                       # 자유 부동(냉난방 없음) 온도

        if occupied is not None and occupied[k]:
            T_set = None
            if T_high is not None and T_new[0] > T_high:
                T_set = T_high
            elif T_low is not None and T_new[0] < T_low:
                T_set = T_low
            if T_set is not None:
                # 실내온도를 알고 있는 값으로 두고 나머지 노드만 풀기 → Φ 역산
                rest = np.linalg.solve(A[1:, 1:], r[1:] - A[1:, 0] * T_set)
                T_new = np.concatenate(([T_set], rest))
                Phi[k] = A[0] @ T_new - r[0]

        T = T_new
        out[k] = T
    return out, Phi

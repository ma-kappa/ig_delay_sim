import math
from collections import deque


class CircuitSimulation:
    def __init__(self):
        self.v_bat = 13.8
        self.r1 = 100e3
        self.r2 = 100e3
        self.v_th = 2.5
        self.c1_uf = 220.0
        self.fast_discharge = False
        self.history = deque(maxlen=600)
        self.reset()

    def reset(self):
        self.ig_on = False
        self.sim_time = 0.0
        self.v_ref = 0.0
        self.v_gate = self.v_bat
        self.tl431_on = False
        self.mosfet_on = False
        self.history.clear()
        self.history.append((0.0, 0.0, False))

    def estimate_delays(self):
        c_f = self.c1_uf * 1e-6
        tau_on = (self.r1 * self.r2 / (self.r1 + self.r2)) * c_f
        v_inf = self.v_bat * self.r2 / (self.r1 + self.r2)
        t_on = -tau_on * math.log(1.0 - self.v_th / v_inf)

        tau_off = 0.45 if self.fast_discharge else self.r2 * c_f
        t_off = tau_off * math.log(v_inf / self.v_th)
        return t_on, t_off

    def advance(self, dt_sim):
        self.sim_time += dt_sim
        c_f = self.c1_uf * 1e-6

        if self.ig_on:
            v_target = self.v_bat * (self.r2 / (self.r1 + self.r2))
            tau = (self.r1 * self.r2 / (self.r1 + self.r2)) * c_f
            self.v_ref = v_target + (self.v_ref - v_target) * math.exp(-dt_sim / tau)
        else:
            tau = 0.45 if self.fast_discharge else self.r2 * c_f
            self.v_ref *= math.exp(-dt_sim / tau)
            if self.v_ref < 0.001:
                self.v_ref = 0.0

        self.tl431_on = self.v_ref >= self.v_th
        if self.tl431_on:
            self.v_gate = max(2.0, self.v_bat - 12.0)
            self.mosfet_on = True
        else:
            self.v_gate = self.v_bat
            self.mosfet_on = False

        self.history.append((self.sim_time, self.v_ref, self.mosfet_on))

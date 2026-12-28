"""TL431とP-MOSFETを使った、IG連動遅延ON/OFF回路の計算モデル。

GUIには依存せず、C1の充放電とTL431・ゲート周辺の状態を計算する。
"""

import math
from collections import deque


# TL431の内部基準電圧。REFがこの電圧に達すると導通する。
TL431_REF_THRESHOLD_V = 2.5
# しきい値ちょうどでの浮動小数点誤差を吸収する、比較用の許容差。
COMPARATOR_NUMERICAL_TOLERANCE_V = 1e-12
# SNVAA58 §3.1は比較器動作時のREFクランプを説明している。TI E2Eでは、REFから
# カソードへの内部ダイオードによる上限を、およそVKA+0.7Vとしている。
TL431_REF_CLAMP_V = 2.7
# REF入力電流の最大値相当である4μAを、クランプ導通前の定電流シンクとして使う。
# 入力電圧が高い領域での実際の挙動は、これと異なる場合がある。
TL431_REF_INPUT_CURRENT_A = 4e-6
# 導通時のカソード電圧の近似値。実際の電圧はカソード電流IKAに依存する。
TL431_ON_CATHODE_V = 2.0
# TIのTL431データシートで、レギュレーションに必要とされる最小カソード電流。
TL431_MIN_CATHODE_CURRENT_A = 1e-3
# この簡略回路で選定した、ゲート保護用ツェナーダイオードの公称電圧。
GATE_ZENER_V = 12.0
# ゲートとTL431カソードの間に入れる直列抵抗Rkの比較用の値。
GATE_CATHODE_RESISTANCE_OHM = 1e3
# 回路図に表示しているR3の値。実部品を変更する場合は、この値も更新する。
GATE_PULLUP_RESISTANCE_OHM = 10e3
# 高速放電ダイオード（オプション）の効果を表す、放電時定数の概算値。
FAST_DISCHARGE_TAU_S = 0.45
# C1とREFの間に入れる直列抵抗Rs（オプション）の比較用の値。
REF_SERIES_RESISTANCE_OHM = 100e3


class CircuitSimulation:
    """遅延ON/OFF回路の状態と時間発展を管理するモデル。

    電圧はV、電流はA、抵抗はΩ、時間は秒で扱う（C1容量のみμF）。
    C1の充放電は、区間ごとに1次RC回路の厳密解で計算する。
    """
    def __init__(self):
        # 回路定数（v_batは+Bと、ON時のIG電圧を兼ねる）
        self.v_bat = 13.8
        self.r1 = 100e3
        self.r2 = 100e3
        self.r3 = GATE_PULLUP_RESISTANCE_OHM
        self.v_th = TL431_REF_THRESHOLD_V
        self.c1_uf = 220.0
        # 画面から切り替える回路オプション
        # ig_off_modeは"open"（オープン）または"ground"（GNDに落ちる）
        self.fast_discharge = False
        self.ig_off_mode = "open"
        self.ref_series_resistor = False
        self.gate_resistor_enabled = False
        # 波形表示用の履歴。上限を超えると古い点から捨てる。
        self.history = deque(maxlen=600)
        self.reset()

    def reset(self):
        """回路定数や選択オプションは残し、動作状態と履歴だけを初期化する。"""
        self.ig_on = False
        self.sim_time = 0.0
        self.v_c1 = 0.0
        self.v_ref = 0.0
        self.v_gate = self.v_bat
        self.v_gs = 0.0
        self.tl431_on = False
        self.mosfet_on = False
        self.tl431_current_a = 0.0
        self.zener_current_a = 0.0
        self.history.clear()
        # 各要素は（時刻, C1電圧, REF電圧, MOSFETのON状態）
        self.history.append((0.0, 0.0, 0.0, False))

    def _capacitance_f(self):
        """C1容量をμFからFに換算して返す。"""
        return self.c1_uf * 1e-6

    def _ref_series_resistance(self):
        """C1–REF間の直列抵抗Rsを返す（直結時は0Ω）。"""
        return REF_SERIES_RESISTANCE_OHM if self.ref_series_resistor else 0.0

    def _trip_cap_voltage(self):
        """REFがしきい値に達する時のC1電圧を返す。

        RsにはREF入力電流による電圧降下が生じるため、その分だけ高くなる。
        """
        return self.v_th + TL431_REF_INPUT_CURRENT_A * self._ref_series_resistance()

    def _charge_parameters(self):
        """非クランプ時の充電について、C1の収束電圧と時定数を返す。

        IG・R1・R2をテブナン等価回路に置き換え、REF入力電流による降下を引く。
        """
        r_th = self.r1 * self.r2 / (self.r1 + self.r2)
        v_divider = self.v_bat * self.r2 / (self.r1 + self.r2)
        v_eq = v_divider - TL431_REF_INPUT_CURRENT_A * r_th
        tau = r_th * self._capacitance_f()
        return v_eq, tau

    def _off_resistance(self):
        """IG OFF時にC1から見た等価放電抵抗を返す。"""
        # GNDに落ちる場合はR1も放電経路になり、R2との並列になる。
        if self.ig_off_mode == "ground":
            r_discharge = self.r1 * self.r2 / (self.r1 + self.r2)
        else:
            r_discharge = self.r2

        # 時定数がFAST_DISCHARGE_TAU_Sになるよう、等価抵抗に逆算する。
        # IGがオープンだとダイオードに電流経路がないため、GND時だけ有効。
        if self.fast_discharge and self.ig_off_mode == "ground":
            return FAST_DISCHARGE_TAU_S / self._capacitance_f()
        return r_discharge

    def _normal_discharge_parameters(self):
        """非クランプ時の放電について、C1の収束電圧と時定数を返す。

        定電流のREF入力も放電に寄与するため、計算上の収束電圧は負になる。
        実際のC1電圧はadvance()で0V以上に制限する。
        """
        r_discharge = self._off_resistance()
        tau = r_discharge * self._capacitance_f()
        v_eq = -TL431_REF_INPUT_CURRENT_A * r_discharge
        return v_eq, tau

    def _clamped_charge_parameters(self):
        """REFクランプ中の充電について、C1の収束電圧と時定数を返す。

        REFを固定電圧源とみなし、R1・R2・Rsが接続されたC1ノードを解く。
        Rsによる除算を含むため、Rsありの場合にだけ使用する。
        """
        r_series = self._ref_series_resistance()
        conductance = 1.0 / self.r1 + 1.0 / self.r2 + 1.0 / r_series
        v_eq = (
            self.v_bat / self.r1 + TL431_REF_CLAMP_V / r_series
        ) / conductance
        tau = self._capacitance_f() / conductance
        return v_eq, tau

    def _clamped_discharge_parameters(self):
        """REFクランプ中の放電について、C1の収束電圧と時定数を返す。

        _clamped_charge_parameters()と同じく、Rsありの場合にだけ使用する。
        """
        r_discharge = self._off_resistance()
        r_series = self._ref_series_resistance()
        conductance = 1.0 / r_discharge + 1.0 / r_series
        v_eq = (TL431_REF_CLAMP_V / r_series) / conductance
        tau = self._capacitance_f() / conductance
        return v_eq, tau

    @staticmethod
    def _time_to_threshold(v_start, v_eq, tau, threshold, rising):
        """1次RC応答がしきい値に達するまでの時間を返す。

        すでに達していれば0、収束電圧の関係で到達しなければ無限大を返す。
        """
        if rising:
            if v_start >= threshold:
                return 0.0
            if v_eq <= threshold:
                return math.inf
            return tau * math.log((v_eq - v_start) / (v_eq - threshold))

        if v_start <= threshold:
            return 0.0
        if v_eq >= threshold:
            return math.inf
        return tau * math.log((v_start - v_eq) / (threshold - v_eq))

    @staticmethod
    def _advance_rc(v_start, v_eq, tau, dt_sim):
        """1次RC応答の厳密解で、dt_sim秒後の電圧を返す。"""
        return v_eq + (v_start - v_eq) * math.exp(-dt_sim / tau)

    def _fully_charged_voltage(self):
        """IG ONを十分長く続けた時のC1電圧を返す。"""
        v_normal_eq, _ = self._charge_parameters()
        if not self.ref_series_resistor:
            return min(v_normal_eq, TL431_REF_CLAMP_V)

        # v_releaseは、REFがクランプ電圧になる境界でのC1電圧。
        # クランプ中の収束電圧が境界以上なら、クランプしたまま安定する。
        v_clamped_eq, _ = self._clamped_charge_parameters()
        v_release = (
            TL431_REF_CLAMP_V
            + TL431_REF_INPUT_CURRENT_A * REF_SERIES_RESISTANCE_OHM
        )
        return v_clamped_eq if v_clamped_eq >= v_release else v_normal_eq

    def estimate_delays(self):
        """ON遅延とOFF遅延の推定値を秒単位の組で返す。

        ON遅延はC1が0Vの状態から、OFF遅延は満充電の状態から計算する。
        しきい値に到達しない条件では無限大になる。
        """
        v_charge_eq, tau_on = self._charge_parameters()
        t_on = self._time_to_threshold(
            0.0, v_charge_eq, tau_on, self._trip_cap_voltage(), rising=True
        )

        v_start_off = self._fully_charged_voltage()
        r_series = self._ref_series_resistance()
        v_release = (
            TL431_REF_CLAMP_V + TL431_REF_INPUT_CURRENT_A * r_series
        )
        t_off = 0.0

        # Rsありで満充電がクランプ領域内なら、まず境界まで放電する時間を加える。
        if r_series and v_start_off > v_release:
            v_clamped_eq, tau_clamped = self._clamped_discharge_parameters()
            t_clamped = self._time_to_threshold(
                v_start_off, v_clamped_eq, tau_clamped, v_release, rising=False
            )
            if math.isinf(t_clamped):
                t_off = math.inf
            else:
                t_off += t_clamped
                v_start_off = v_release

        # 残りは、クランプ解除後の通常放電でしきい値に下がるまでの時間。
        if not math.isinf(t_off):
            v_discharge_eq, tau_off = self._normal_discharge_parameters()
            t_off += self._time_to_threshold(
                v_start_off,
                v_discharge_eq,
                tau_off,
                self._trip_cap_voltage(),
                rising=False,
            )
        return t_on, t_off

    def advance(self, dt_sim):
        """シミュレーションをdt_sim秒進め、各部の状態と履歴を更新する。"""
        self.sim_time += dt_sim
        remaining = max(0.0, dt_sim)
        r_series = self._ref_series_resistance()
        v_trip = self._trip_cap_voltage()
        v_release = TL431_REF_CLAMP_V + TL431_REF_INPUT_CURRENT_A * r_series

        # しきい値やクランプ境界をまたぐ場合は、その時点で刻みを分割し、
        # 残り時間を次の区間の式で計算する。回数の上限は無限ループ防止用。
        for _ in range(8):
            if remaining <= 1e-12:
                break

            # TL431遮断中：IG ONなら充電、IG OFFなら通常放電
            if not self.tl431_on:
                if self.ig_on:
                    v_eq, tau = self._charge_parameters()
                    t_cross = self._time_to_threshold(
                        self.v_c1, v_eq, tau, v_trip, rising=True
                    )
                    if t_cross <= remaining:
                        self.v_c1 = v_trip
                        self.tl431_on = True
                        remaining = max(0.0, remaining - t_cross)
                        continue
                    self.v_c1 = self._advance_rc(
                        self.v_c1, v_eq, tau, remaining
                    )
                else:
                    v_eq, tau = self._normal_discharge_parameters()
                    self.v_c1 = self._advance_rc(
                        self.v_c1, v_eq, tau, remaining
                    )
                remaining = 0.0
                continue

            # TL431導通中かつIG ON
            if self.ig_on:
                if r_series == 0.0:
                    # 直結ではC1とREFが同電位のため、C1もクランプ電圧で止まる。
                    if self.v_c1 >= TL431_REF_CLAMP_V:
                        self.v_c1 = TL431_REF_CLAMP_V
                        remaining = 0.0
                        continue
                    v_eq, tau = self._charge_parameters()
                    if v_eq > TL431_REF_CLAMP_V:
                        t_clamp = self._time_to_threshold(
                            self.v_c1,
                            v_eq,
                            tau,
                            TL431_REF_CLAMP_V,
                            rising=True,
                        )
                        if t_clamp <= remaining:
                            self.v_c1 = TL431_REF_CLAMP_V
                            remaining = max(0.0, remaining - t_clamp)
                            continue
                    self.v_c1 = self._advance_rc(
                        self.v_c1, v_eq, tau, remaining
                    )
                    remaining = 0.0
                    continue

                # Rsあり・クランプ前：境界に達するまでは通常の充電式で進める。
                if self.v_c1 < v_release:
                    v_eq, tau = self._charge_parameters()
                    if v_eq > v_release:
                        t_release = self._time_to_threshold(
                            self.v_c1, v_eq, tau, v_release, rising=True
                        )
                        if t_release <= remaining:
                            self.v_c1 = v_release
                            remaining = max(0.0, remaining - t_release)
                            continue
                    self.v_c1 = self._advance_rc(
                        self.v_c1, v_eq, tau, remaining
                    )
                    remaining = 0.0
                    continue

                # Rsあり・クランプ中：REFを固定したままC1の充電が続く。
                # 収束電圧が境界より低い場合は、境界まで下がってクランプが外れる。
                v_eq, tau = self._clamped_charge_parameters()
                if v_eq < v_release:
                    t_release = self._time_to_threshold(
                        self.v_c1, v_eq, tau, v_release, rising=False
                    )
                    if t_release <= remaining:
                        self.v_c1 = v_release
                        remaining = max(0.0, remaining - t_release)
                        continue
                self.v_c1 = self._advance_rc(self.v_c1, v_eq, tau, remaining)
                remaining = 0.0
                continue

            # TL431導通中かつIG OFF：Rsありなら、まずクランプ中の放電を計算する。
            if r_series and self.v_c1 > v_release:
                v_eq, tau = self._clamped_discharge_parameters()
                t_release = self._time_to_threshold(
                    self.v_c1, v_eq, tau, v_release, rising=False
                )
                if t_release <= remaining:
                    self.v_c1 = v_release
                    remaining = max(0.0, remaining - t_release)
                    continue
                self.v_c1 = self._advance_rc(self.v_c1, v_eq, tau, remaining)
                remaining = 0.0
                continue

            # クランプ領域を抜けた後の通常放電（TL431の遮断はループ後に判定）
            v_eq, tau = self._normal_discharge_parameters()
            self.v_c1 = self._advance_rc(self.v_c1, v_eq, tau, remaining)
            remaining = 0.0

        # 負の電圧を防ぎ、1mV未満の残留電圧は0Vとして扱う。
        self.v_c1 = max(0.0, self.v_c1)
        if self.v_c1 < 0.001:
            self.v_c1 = 0.0
        self._update_ref_voltage()

        # REF電圧からTL431の状態を確定する。IG OFF時は、しきい値ちょうどまで
        # 下がった時点で遮断とみなし、推定したOFF遅延と一致させる。
        if self.tl431_on and (
            self.v_ref < self.v_th - COMPARATOR_NUMERICAL_TOLERANCE_V
            or (
                not self.ig_on
                and self.v_ref <= self.v_th + COMPARATOR_NUMERICAL_TOLERANCE_V
            )
        ):
            self.tl431_on = False
            self._update_ref_voltage()
        elif not self.tl431_on and self.v_ref >= (
            self.v_th - COMPARATOR_NUMERICAL_TOLERANCE_V
        ):
            self.tl431_on = True
            self._update_ref_voltage()

        # 遮断中はR3がゲートを+Bに引き上げるため、VGSと各電流は0になる。
        if self.tl431_on:
            self._update_gate_on()
        else:
            self.v_gate = self.v_bat
            self.v_gs = 0.0
            self.tl431_current_a = 0.0
            self.zener_current_a = 0.0
        self.mosfet_on = self.tl431_on

        self.history.append(
            (self.sim_time, self.v_c1, self.v_ref, self.mosfet_on)
        )

    def _update_ref_voltage(self):
        """C1電圧とTL431の状態からREF電圧を求める。"""
        r_series = self._ref_series_resistance()
        if self.tl431_on and self.v_c1 >= (
            TL431_REF_CLAMP_V + TL431_REF_INPUT_CURRENT_A * r_series
        ):
            self.v_ref = TL431_REF_CLAMP_V
        else:
            self.v_ref = max(
                0.0, self.v_c1 - TL431_REF_INPUT_CURRENT_A * r_series
            )

    def _update_gate_on(self):
        """TL431導通時のゲート電圧・VGS・各部の電流を求める。"""
        if self.gate_resistor_enabled:
            r_k = GATE_CATHODE_RESISTANCE_OHM
            # ツェナーが導通しない場合のVGSは、R3とRkの分圧で決まる。
            unclamped_vgs = (
                (self.v_bat - TL431_ON_CATHODE_V)
                * self.r3
                / (self.r3 + r_k)
            )
            vgs_magnitude = min(unclamped_vgs, GATE_ZENER_V)
            self.v_gate = self.v_bat - vgs_magnitude
            self.v_gs = -vgs_magnitude
            self.tl431_current_a = (
                self.v_gate - TL431_ON_CATHODE_V
            ) / r_k
            # TL431の電流のうち、R3を流れる分を除いた残りがツェナー電流になる。
            r3_current = (self.v_bat - self.v_gate) / self.r3
            self.zener_current_a = max(
                0.0, self.tl431_current_a - r3_current
            )
        else:
            # Rkなし：ゲートはカソード電圧まで下がるが、VGSはツェナー電圧で制限する。
            self.v_gate = max(
                TL431_ON_CATHODE_V, self.v_bat - GATE_ZENER_V
            )
            self.v_gs = self.v_gate - self.v_bat
            if self.v_bat - self.v_gate >= GATE_ZENER_V:
                # Rkがないとツェナー電流を制限する要素がなく、電流値を定義できない。
                self.zener_current_a = None
                self.tl431_current_a = None
            else:
                self.zener_current_a = 0.0
                self.tl431_current_a = (
                    self.v_bat - self.v_gate
                ) / self.r3

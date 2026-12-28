"""circuit_simulation.pyの計算モデルに対する単体テスト。"""

import unittest

from circuit_simulation import (
    GATE_CATHODE_RESISTANCE_OHM,
    GATE_ZENER_V,
    TL431_ON_CATHODE_V,
    TL431_REF_CLAMP_V,
    TL431_REF_INPUT_CURRENT_A,
    TL431_REF_THRESHOLD_V,
    CircuitSimulation,
)


class CircuitSimulationTests(unittest.TestCase):
    """遅延推定、REFクランプ、ゲート保護、放電条件、リセットを検証する。"""
    # 推定した遅延だけ時間を進めると、ちょうどしきい値でON/OFFが切り替わること
    def test_estimated_delays_match_advance_with_each_ref_and_ig_configuration(self):
        for ref_series in (False, True):
            for mode in ("open", "ground"):
                for fast_discharge in (False, True):
                    with self.subTest(
                        ref_series=ref_series,
                        mode=mode,
                        fast_discharge=fast_discharge,
                    ):
                        circuit = CircuitSimulation()
                        circuit.ref_series_resistor = ref_series
                        circuit.ig_off_mode = mode
                        circuit.fast_discharge = fast_discharge
                        t_on, t_off = circuit.estimate_delays()

                        circuit.ig_on = True
                        circuit.advance(t_on)
                        self.assertAlmostEqual(circuit.v_ref, circuit.v_th, places=9)
                        self.assertTrue(circuit.tl431_on)

                        # 満充電になるまで十分に進めてから、OFF遅延を確認する。
                        circuit.advance(1000.0)
                        circuit.ig_on = False
                        circuit.advance(t_off)
                        self.assertAlmostEqual(circuit.v_ref, circuit.v_th, places=9)
                        self.assertFalse(circuit.tl431_on)

    # 標準条件の遅延が、READMEの表に対応する期待値と一致すること
    def test_nominal_delay_estimates_match_direct_and_series_resistor_models(self):
        expected = {
            (False, "open"): (5.137, 1.467),
            (False, "ground"): (5.137, 0.786),
            (True, "open"): (6.238, 10.793),
            (True, "ground"): (6.238, 6.097),
        }
        for (ref_series, mode), values in expected.items():
            # 期待値は（ON遅延, OFF遅延）の秒数
            circuit = CircuitSimulation()
            circuit.ref_series_resistor = ref_series
            circuit.ig_off_mode = mode
            delays = circuit.estimate_delays()
            with self.subTest(ref_series=ref_series, mode=mode):
                self.assertAlmostEqual(delays[0], values[0], places=3)
                self.assertAlmostEqual(delays[1], values[1], places=3)

    # TL431導通中のREFが上限を超えず、直結時はC1とREFが同電位になること
    def test_ref_is_clamped_at_or_below_2_7v_when_tl431_is_on(self):
        for ref_series in (False, True):
            circuit = CircuitSimulation()
            circuit.ref_series_resistor = ref_series
            circuit.ig_on = True
            circuit.advance(1000.0)

            with self.subTest(ref_series=ref_series):
                self.assertTrue(circuit.tl431_on)
                self.assertLessEqual(circuit.v_ref, TL431_REF_CLAMP_V)
                if ref_series:
                    self.assertGreater(circuit.v_c1, circuit.v_ref)
                else:
                    self.assertAlmostEqual(circuit.v_c1, circuit.v_ref)

    # Rsありでは、REFのクランプ中もC1がより高い電圧まで充電されること
    def test_series_resistor_allows_c1_above_the_ref_clamp(self):
        circuit = CircuitSimulation()
        circuit.ref_series_resistor = True
        circuit.ig_on = True
        circuit.advance(1000.0)

        self.assertAlmostEqual(circuit.v_ref, TL431_REF_CLAMP_V)
        self.assertAlmostEqual(circuit.v_c1, 5.5, places=3)
        self.assertGreater(
            circuit.v_c1 - circuit.v_ref,
            TL431_REF_INPUT_CURRENT_A * 100e3,
        )

    # Rkありの場合のVGSとツェナー電流が、電源電圧とR3ごとの理論値に合うこと
    def test_gate_voltage_and_zener_current_for_supply_and_r3_values(self):
        for r3 in (10e3, 4.7e3):
            for v_bat in (9.0, 12.0, 15.0, 24.0, 35.0):
                circuit = CircuitSimulation()
                circuit.r3 = r3
                circuit.v_bat = v_bat
                circuit.gate_resistor_enabled = True
                circuit.v_c1 = circuit.v_th
                circuit.advance(0.0)

                # モデルとは別に、分圧とキルヒホッフの電流則から期待値を求める。
                vgs_magnitude = min(
                    GATE_ZENER_V,
                    (v_bat - TL431_ON_CATHODE_V)
                    * r3
                    / (r3 + GATE_CATHODE_RESISTANCE_OHM),
                )
                expected_ik = (
                    v_bat - vgs_magnitude - TL431_ON_CATHODE_V
                ) / GATE_CATHODE_RESISTANCE_OHM
                expected_izd = max(0.0, expected_ik - vgs_magnitude / r3)
                with self.subTest(r3=r3, v_bat=v_bat):
                    self.assertAlmostEqual(-circuit.v_gs, vgs_magnitude)
                    self.assertAlmostEqual(circuit.zener_current_a, expected_izd)
                    # この電圧範囲ではVGSが12V未満となり、ツェナーは導通しない。
                    if v_bat in (9.0, 12.0, 15.0):
                        self.assertAlmostEqual(circuit.zener_current_a, 0.0)

    # Rkなしでツェナーが導通する条件では、電流を未定義（None）とすること
    def test_unprotected_zener_current_is_reported_as_undefined(self):
        circuit = CircuitSimulation()
        circuit.v_bat = 24.0
        circuit.v_c1 = circuit.v_th
        circuit.advance(0.0)

        self.assertIsNone(circuit.zener_current_a)
        self.assertIsNone(circuit.tl431_current_a)

    # 高速放電は、IGがGNDに落ちる場合にだけ効くこと
    def test_fast_discharge_only_applies_when_ig_falls_to_ground(self):
        open_normal = CircuitSimulation()
        open_fast = CircuitSimulation()
        open_fast.fast_discharge = True
        open_fast.ig_off_mode = "open"
        ground_normal = CircuitSimulation()
        ground_normal.ig_off_mode = "ground"
        ground_fast = CircuitSimulation()
        ground_fast.fast_discharge = True
        ground_fast.ig_off_mode = "ground"

        for circuit in (open_normal, open_fast, ground_normal, ground_fast):
            circuit.v_c1 = 6.9
            circuit.tl431_on = True
            circuit.advance(0.165)

        self.assertAlmostEqual(open_fast.v_c1, open_normal.v_c1)
        self.assertLess(ground_fast.v_c1, ground_normal.v_c1)

    # リセットで動作状態と履歴が初期値に戻ること
    def test_reset_restores_initial_simulation_state(self):
        circuit = CircuitSimulation()
        circuit.ig_on = True
        circuit.advance(0.165)

        circuit.reset()

        self.assertFalse(circuit.ig_on)
        self.assertEqual(circuit.sim_time, 0.0)
        self.assertEqual(circuit.v_c1, 0.0)
        self.assertEqual(circuit.v_ref, 0.0)
        self.assertEqual(circuit.v_gate, circuit.v_bat)
        self.assertEqual(circuit.v_gs, 0.0)
        self.assertEqual(list(circuit.history), [(0.0, 0.0, 0.0, False)])


if __name__ == "__main__":
    unittest.main()

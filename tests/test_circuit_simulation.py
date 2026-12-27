import unittest

from circuit_simulation import CircuitSimulation


class CircuitSimulationTests(unittest.TestCase):
    def test_charging_turns_on_at_expected_delay(self):
        circuit = CircuitSimulation()
        circuit.ig_on = True

        for _ in range(100):
            circuit.advance(0.165)
            if circuit.mosfet_on:
                break

        self.assertTrue(circuit.mosfet_on)
        self.assertAlmostEqual(circuit.sim_time, 4.95)
        self.assertGreaterEqual(circuit.v_ref, circuit.v_th)

    def test_fast_discharge_is_faster_than_normal_discharge(self):
        normal = CircuitSimulation()
        normal.v_ref = 6.9
        normal.advance(0.165)

        fast = CircuitSimulation()
        fast.v_ref = 6.9
        fast.fast_discharge = True
        fast.advance(0.165)

        self.assertLess(fast.v_ref, normal.v_ref)

    def test_reset_restores_initial_simulation_state(self):
        circuit = CircuitSimulation()
        circuit.ig_on = True
        circuit.advance(0.165)

        circuit.reset()

        self.assertFalse(circuit.ig_on)
        self.assertEqual(circuit.sim_time, 0.0)
        self.assertEqual(circuit.v_ref, 0.0)
        self.assertEqual(circuit.v_gate, circuit.v_bat)
        self.assertEqual(list(circuit.history), [(0.0, 0.0, False)])


if __name__ == "__main__":
    unittest.main()

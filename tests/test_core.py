"""Tests for the Semaphore Protocol core simulation.

The behavioural tests assert the contract's honest expectations:
fog degrades flags, repetition buys reliability at throughput cost,
priority helps urgent traffic while routine delay is measured,
jamming hurts radio and not flags, a cut wire makes the packet link
simply not exist, and packet links crush flags wherever they work.
"""

import json
import unittest
from itertools import combinations

from semaphore import (
    POLICIES,
    SCENARIOS,
    SYMBOLS,
    decode_pair,
    encode_symbol,
    normalize_message,
    simulate,
)

CONTRACT_METRICS = {
    "messages_sent",
    "messages_delivered",
    "message_success_rate",
    "symbols_sent",
    "throughput_symbols_per_tick",
    "mean_latency_ticks",
    "p95_latency_ticks",
    "symbol_error_rate",
    "repeats_used",
    "routine_mean_latency",
    "urgent_mean_latency",
    "undelivered",
}


def without_scenario(result):
    return {k: v for k, v in result.items() if k != "scenario"}


class AlphabetTest(unittest.TestCase):
    def test_28_symbols(self):
        self.assertEqual(len(SYMBOLS), 28)
        self.assertEqual(len(set(SYMBOLS)), 28)
        for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ !":
            self.assertIn(ch, SYMBOLS)

    def test_pairs_are_all_unordered_distinct_positions(self):
        pairs = [encode_symbol(ch) for ch in SYMBOLS]
        self.assertEqual(set(pairs), set(combinations(range(8), 2)))
        for a, b in pairs:
            self.assertNotEqual(a, b)
            self.assertTrue(0 <= a <= 7 and 0 <= b <= 7)

    def test_roundtrip_every_symbol(self):
        for ch in SYMBOLS:
            self.assertEqual(decode_pair(*encode_symbol(ch)), ch)

    def test_decode_is_order_insensitive(self):
        for a, b in combinations(range(8), 2):
            self.assertEqual(decode_pair(a, b), decode_pair(b, a))

    def test_decode_rejects_equal_arms(self):
        for pos in range(8):
            with self.assertRaises(ValueError):
                decode_pair(pos, pos)

    def test_decode_rejects_out_of_range(self):
        for a, b in [(-1, 3), (0, 8), (8, 9), (-2, -1)]:
            with self.assertRaises(ValueError):
                decode_pair(a, b)

    def test_encode_lowercase_and_rejects_unknown(self):
        self.assertEqual(encode_symbol("a"), encode_symbol("A"))
        for bad in ("?", "1", "", "AB", "\n"):
            with self.assertRaises(ValueError):
                encode_symbol(bad)

    def test_normalize_maps_unknown_to_space_and_counts(self):
        normalized, mapped = normalize_message("hold-position, 2nd tower!")
        self.assertEqual(normalized, "HOLD POSITION   ND TOWER!")
        self.assertEqual(mapped, 3)
        self.assertTrue(all(ch in SYMBOLS for ch in normalized))
        self.assertEqual(normalize_message("CLEAR"), ("CLEAR", 0))


class ApiTest(unittest.TestCase):
    def test_policies_and_scenarios(self):
        self.assertEqual(
            POLICIES, ("semaphore", "semaphore_bare", "radio", "packet"))
        self.assertEqual(
            SCENARIOS,
            ("clear", "fog", "dense_fog", "night", "jamming",
             "wire_cut", "priority_burst", "long_chain"))

    def test_unknown_policy_scenario_and_ticks_raise(self):
        with self.assertRaises(ValueError):
            simulate("smoke_signals", "clear")
        with self.assertRaises(ValueError):
            simulate("semaphore", "blizzard")
        with self.assertRaises(ValueError):
            simulate("semaphore", "clear", ticks=0)
        with self.assertRaises(ValueError):
            simulate("semaphore", "clear", ticks=-5)

    def test_deterministic_per_policy_scenario_seed(self):
        for policy in POLICIES:
            first = simulate(policy, "fog", seed=7)
            second = simulate(policy, "fog", seed=7)
            self.assertEqual(first, second)

    def test_different_seed_changes_outcome(self):
        self.assertNotEqual(
            simulate("semaphore", "fog", seed=1),
            simulate("semaphore", "fog", seed=2))

    def test_identical_stream_across_policies(self):
        for scenario in SCENARIOS:
            results = [simulate(p, scenario, seed=99) for p in POLICIES]
            for key in ("messages_sent", "symbols_offered",
                        "urgent_messages", "routine_messages"):
                self.assertEqual(
                    len({r[key] for r in results}), 1,
                    f"{key} differs across policies in {scenario}")

    def test_metrics_sane_for_every_policy_and_scenario(self):
        for scenario in SCENARIOS:
            for policy in POLICIES:
                with self.subTest(policy=policy, scenario=scenario):
                    r = simulate(policy, scenario)
                    self.assertTrue(CONTRACT_METRICS <= set(r))
                    json.dumps(r)  # JSON-serialisable
                    self.assertGreater(r["messages_sent"], 0)
                    self.assertEqual(
                        r["messages_delivered"] + r["undelivered"],
                        r["messages_sent"])
                    self.assertLessEqual(
                        r["messages_correct"], r["messages_delivered"])
                    self.assertAlmostEqual(
                        r["message_success_rate"],
                        r["messages_correct"] / r["messages_sent"])
                    for key in ("message_success_rate",
                                "symbol_error_rate"):
                        self.assertTrue(0.0 <= r[key] <= 1.0, key)
                    for key in ("symbols_sent", "repeats_used",
                                 "throughput_symbols_per_tick",
                                 "mean_latency_ticks", "p95_latency_ticks",
                                 "routine_mean_latency",
                                 "urgent_mean_latency"):
                        self.assertGreaterEqual(r[key], 0, key)
                    if r["messages_delivered"]:
                        self.assertGreaterEqual(
                            r["p95_latency_ticks"],
                            r["mean_latency_ticks"] * 0.5)
                    self.assertLessEqual(r["ticks_elapsed"], r["ticks"])

    def test_tick_cap_counts_undelivered(self):
        r = simulate("semaphore", "clear", ticks=10)
        self.assertEqual(r["messages_delivered"], 0)
        self.assertEqual(r["undelivered"], r["messages_sent"])
        self.assertEqual(r["ticks_elapsed"], 10)
        self.assertEqual(r["mean_latency_ticks"], 0.0)


class BehaviourTest(unittest.TestCase):
    def test_fog_degrades_flags_monotonically(self):
        clear = simulate("semaphore", "clear")
        night = simulate("semaphore", "night")
        fog = simulate("semaphore", "fog")
        dense = simulate("semaphore", "dense_fog")
        errors = [r["symbol_error_rate"]
                  for r in (clear, night, fog, dense)]
        self.assertEqual(errors, sorted(errors))
        self.assertLess(clear["symbol_error_rate"], 0.01)
        self.assertGreater(dense["symbol_error_rate"], 0.1)
        # Exact delivery collapses in fog even though messages arrive.
        self.assertGreater(clear["message_success_rate"], 0.9)
        self.assertLess(fog["message_success_rate"], 0.2)
        self.assertEqual(fog["messages_delivered"], fog["messages_sent"])

    def test_repetition_helps_reliability_at_throughput_cost(self):
        coded = simulate("semaphore", "fog")
        bare = simulate("semaphore_bare", "fog")
        self.assertLess(coded["symbol_error_rate"],
                        bare["symbol_error_rate"])
        clear_coded = simulate("semaphore", "clear")
        clear_bare = simulate("semaphore_bare", "clear")
        self.assertGreater(clear_coded["message_success_rate"],
                           clear_bare["message_success_rate"])
        # The cost is proportional: ~3x the transmissions, lower
        # delivered-symbol throughput, higher latency.
        self.assertEqual(clear_bare["repeats_used"], 0)
        self.assertGreater(clear_coded["repeats_used"], 0)
        self.assertAlmostEqual(
            clear_coded["symbols_sent"] / clear_bare["symbols_sent"],
            3.0, places=6)
        self.assertLess(clear_coded["throughput_symbols_per_tick"],
                        clear_bare["throughput_symbols_per_tick"])
        self.assertGreater(clear_coded["mean_latency_ticks"],
                           clear_bare["mean_latency_ticks"])

    def test_priority_helps_urgent_and_routine_delay_is_measured(self):
        burst = simulate("semaphore", "priority_burst")
        self.assertGreater(burst["urgent_messages"],
                           burst["routine_messages"])
        self.assertLess(burst["urgent_mean_latency"],
                        burst["routine_mean_latency"])
        # Routine traffic is delayed, not dropped or hidden.
        self.assertEqual(burst["undelivered"], 0)
        self.assertGreater(burst["routine_mean_latency"],
                           burst["mean_latency_ticks"])
        # Without priority (bare FIFO) urgent gets no such advantage.
        bare = simulate("semaphore_bare", "priority_burst")
        self.assertGreater(
            bare["urgent_mean_latency"] / bare["routine_mean_latency"],
            burst["urgent_mean_latency"] / burst["routine_mean_latency"])

    def test_wire_cut_packet_undelivered_flags_unaffected(self):
        packet = simulate("packet", "wire_cut")
        self.assertEqual(packet["messages_delivered"], 0)
        self.assertEqual(packet["undelivered"], packet["messages_sent"])
        self.assertEqual(packet["symbols_sent"], 0)
        self.assertEqual(packet["message_success_rate"], 0.0)
        flags = simulate("semaphore", "wire_cut")
        self.assertEqual(flags["messages_delivered"],
                         flags["messages_sent"])
        self.assertGreater(flags["message_success_rate"], 0.9)
        # Radio also still works when the wire is cut.
        radio = simulate("radio", "wire_cut")
        self.assertEqual(radio["messages_delivered"],
                         radio["messages_sent"])

    def test_jamming_hurts_radio_not_flags(self):
        radio_clear = simulate("radio", "clear")
        radio_jammed = simulate("radio", "jamming")
        self.assertGreater(radio_jammed["symbol_error_rate"],
                           radio_clear["symbol_error_rate"] + 0.3)
        self.assertGreater(radio_jammed["mean_latency_ticks"],
                           radio_clear["mean_latency_ticks"] * 3)
        self.assertGreater(radio_jammed["repeats_used"],
                           radio_clear["repeats_used"])
        # Flags are exactly unaffected by jamming (paired stream).
        self.assertEqual(
            without_scenario(simulate("semaphore", "jamming")),
            without_scenario(simulate("semaphore", "clear")))

    def test_radio_and_packet_are_fog_immune(self):
        for policy in ("radio", "packet"):
            self.assertEqual(
                without_scenario(simulate(policy, "dense_fog")),
                without_scenario(simulate(policy, "clear")))

    def test_packet_links_crush_flags_where_they_work(self):
        flags = simulate("semaphore", "clear")
        for policy in ("radio", "packet"):
            r = simulate(policy, "clear")
            self.assertLess(r["mean_latency_ticks"],
                            flags["mean_latency_ticks"] / 10)
            self.assertGreater(r["throughput_symbols_per_tick"],
                               flags["throughput_symbols_per_tick"] * 3)
            self.assertEqual(r["message_success_rate"], 1.0)
        self.assertLess(simulate("packet", "clear")["mean_latency_ticks"],
                        simulate("radio", "clear")["mean_latency_ticks"])

    def test_long_chain_compounds_latency_and_errors(self):
        short = simulate("semaphore_bare", "clear")
        long = simulate("semaphore_bare", "long_chain")
        self.assertGreater(long["mean_latency_ticks"],
                           short["mean_latency_ticks"])
        self.assertLess(long["message_success_rate"],
                        short["message_success_rate"])
        self.assertGreater(long["symbols_sent"], short["symbols_sent"])
        coded_long = simulate("semaphore", "long_chain")
        self.assertGreater(coded_long["mean_latency_ticks"],
                           simulate("semaphore", "clear")
                           ["mean_latency_ticks"])
        self.assertEqual(coded_long["undelivered"], 0)


if __name__ == "__main__":
    unittest.main()

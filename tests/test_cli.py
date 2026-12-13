"""Tests for bin/semaphore and bench/bench.py.

These tests must pass WITHOUT semaphore/core.py present (Slice A builds
it in parallel). Core absence is simulated honestly by copying
bin/semaphore and bench/bench.py into a temporary tree that contains no
semaphore package, then running them there. Core-dependent paths are
skipped cleanly when the core is absent and exercised when it exists.

Exit-code contract: 0 success, 2 usage/refusal (incl. core absent),
1 runtime error.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(REPO_ROOT, "bin", "semaphore")
BENCH = os.path.join(REPO_ROOT, "bench", "bench.py")


def clean_env():
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return env


def run(argv, cwd):
    return subprocess.run(
        argv,
        cwd=cwd,
        env=clean_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        timeout=60,
    )


def run_cli(args, cwd=REPO_ROOT, cli=CLI):
    return run([sys.executable, cli] + args, cwd=cwd)


def core_present():
    if REPO_ROOT not in sys.path:
        sys.path.insert(0, REPO_ROOT)
    try:
        from semaphore.core import POLICIES, SCENARIOS, simulate  # noqa: F401
    except ImportError:
        return False
    return True


class NoCoreTreeTestCase(unittest.TestCase):
    """A temp tree with bin/ + bench/ but no semaphore package."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="semaphore-no-core-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        os.makedirs(os.path.join(self.tmp, "bin"))
        os.makedirs(os.path.join(self.tmp, "bench"))
        self.cli = os.path.join(self.tmp, "bin", "semaphore")
        self.bench = os.path.join(self.tmp, "bench", "bench.py")
        shutil.copyfile(CLI, self.cli)
        shutil.copyfile(BENCH, self.bench)
        self.results = os.path.join(self.tmp, "bench", "results.json")


class ArgumentParsingTest(unittest.TestCase):
    def test_no_arguments_is_usage_error(self):
        result = run_cli([])
        self.assertEqual(result.returncode, 2)
        self.assertIn("usage", result.stderr.lower())

    def test_unknown_command_is_usage_error(self):
        result = run_cli(["frobnicate"])
        self.assertEqual(result.returncode, 2)

    def test_unknown_flag_is_usage_error(self):
        result = run_cli(["sim", "--frobnicate"])
        self.assertEqual(result.returncode, 2)

    def test_missing_flag_value_is_usage_error(self):
        result = run_cli(["sim", "--policy"])
        self.assertEqual(result.returncode, 2)

    def test_non_integer_seed_is_usage_error(self):
        result = run_cli(["sim", "--seed", "not-a-number"])
        self.assertEqual(result.returncode, 2)

    def test_help_succeeds_and_lists_commands(self):
        result = run_cli(["--help"])
        self.assertEqual(result.returncode, 0)
        for command in ("demo", "bench", "sim"):
            self.assertIn(command, result.stdout)

    def test_subcommand_help_succeeds(self):
        for command in ("demo", "sim", "bench"):
            result = run_cli([command, "--help"])
            self.assertEqual(result.returncode, 0, command)


class CoreAbsentTest(NoCoreTreeTestCase):
    def test_sim_refuses_without_core(self):
        result = run_cli(["sim"], cwd=self.tmp, cli=self.cli)
        self.assertEqual(result.returncode, 2)
        self.assertIn("core unavailable", result.stderr)

    def test_demo_refuses_without_core(self):
        result = run_cli(["demo"], cwd=self.tmp, cli=self.cli)
        self.assertEqual(result.returncode, 2)
        self.assertIn("core unavailable", result.stderr)

    def test_cli_bench_refuses_without_core_and_writes_nothing(self):
        result = run_cli(["bench"], cwd=self.tmp, cli=self.cli)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(
            os.path.exists(self.results),
            "bench must not fabricate results.json without the core",
        )

    def test_bench_script_refuses_without_core_and_writes_nothing(self):
        output = os.path.join(self.tmp, "out", "results.json")
        result = run(
            [sys.executable, self.bench, "--output", output], cwd=self.tmp
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("refusing", result.stderr.lower())
        self.assertFalse(os.path.exists(output))
        self.assertFalse(os.path.exists(self.results))


class BenchArgumentTest(NoCoreTreeTestCase):
    def test_bench_help_succeeds(self):
        result = run([sys.executable, self.bench, "--help"], cwd=self.tmp)
        self.assertEqual(result.returncode, 0)
        self.assertIn("--seeds", result.stdout)

    def test_bench_unknown_flag_is_usage_error(self):
        result = run([sys.executable, self.bench, "--frobnicate"], cwd=self.tmp)
        self.assertEqual(result.returncode, 2)

    def test_bench_requires_at_least_five_seeds(self):
        result = run(
            [sys.executable, self.bench, "--seeds", "2"], cwd=self.tmp
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn(">= 5", result.stderr)
        self.assertFalse(os.path.exists(self.results))

    def test_bench_non_integer_seeds_is_usage_error(self):
        result = run(
            [sys.executable, self.bench, "--seeds", "many"], cwd=self.tmp
        )
        self.assertEqual(result.returncode, 2)


@unittest.skipUnless(core_present(), "semaphore core not present yet")
class CorePresentTest(unittest.TestCase):
    def test_sim_succeeds(self):
        result = run_cli(
            ["sim", "--policy", "semaphore", "--scenario", "clear", "--seed", "42"]
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("policy:", result.stdout)
        self.assertIn("messages_delivered", result.stdout)

    def test_sim_unknown_policy_is_usage_error(self):
        result = run_cli(["sim", "--policy", "carrier-pigeon"])
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown policy", result.stderr)

    def test_sim_unknown_scenario_is_usage_error(self):
        result = run_cli(["sim", "--scenario", "hailstorm"])
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown scenario", result.stderr)

    def test_demo_succeeds(self):
        result = run_cli(["demo", "--scenario", "clear", "--seed", "42"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("simulation only", result.stdout)


if __name__ == "__main__":
    unittest.main()

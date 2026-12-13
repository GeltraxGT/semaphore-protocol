#!/usr/bin/env python3
"""Benchmark harness for the Semaphore Protocol simulation.

Runs every policy against every scenario over at least five seeds,
averages the metrics, and writes bench/results.json.

Honesty rules (see SPEC.md section 11):
- If the simulation core (semaphore.core) cannot be imported, this
  script refuses: it exits 2 and writes NO results file. It never
  fabricates numbers.
- All policies x all scenarios are reported, including the cells
  where flags lose badly.
- Results are simulation output, labelled as such in the JSON.

Exit codes: 0 success, 2 usage error / refusal (including core
absent), 1 runtime error during simulation or writing.

Python stdlib only.
"""

import argparse
import json
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUTPUT = os.path.join(REPO_ROOT, "bench", "results.json")
DEFAULT_SEED_COUNT = 5
FIRST_SEED = 42


def _names(value):
    """Normalise POLICIES / SCENARIOS (tuple, list, or dict) to a list of str."""
    if isinstance(value, dict):
        return [str(k) for k in value.keys()]
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value]


def load_core():
    """Import the simulation core, or raise ImportError with context."""
    if REPO_ROOT not in sys.path:
        sys.path.insert(0, REPO_ROOT)
    from semaphore.core import POLICIES, SCENARIOS, simulate

    return simulate, _names(POLICIES), _names(SCENARIOS)


def average_metrics(runs):
    """Average numeric metrics across runs; ignore non-numeric values."""
    totals = {}
    counts = {}
    for metrics in runs:
        for key, value in metrics.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            totals[key] = totals.get(key, 0.0) + float(value)
            counts[key] = counts.get(key, 0) + 1
    return {key: totals[key] / counts[key] for key in sorted(totals)}


def run_benchmark(simulate, policies, scenarios, seeds):
    """Run all policies x scenarios x seeds; return list of result entries."""
    results = []
    for policy in policies:
        for scenario in scenarios:
            runs = []
            for seed in seeds:
                metrics = simulate(policy, scenario, seed=seed)
                if not isinstance(metrics, dict):
                    raise RuntimeError(
                        "simulate(%r, %r, seed=%r) returned %r, expected dict"
                        % (policy, scenario, seed, type(metrics).__name__)
                    )
                runs.append({"seed": seed, "metrics": metrics})
            results.append(
                {
                    "policy": policy,
                    "scenario": scenario,
                    "averages": average_metrics([r["metrics"] for r in runs]),
                    "runs": runs,
                }
            )
    return results


def write_results(output_path, payload):
    """Write JSON atomically: temp file in the same directory, then rename."""
    directory = os.path.dirname(os.path.abspath(output_path))
    os.makedirs(directory, exist_ok=True)
    tmp_path = os.path.join(directory, ".results.json.tmp")
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp_path, output_path)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="bench.py",
        description=(
            "Run all semaphore-protocol policies x scenarios over "
            ">=5 seeds and write averaged results as JSON. "
            "Simulation only; refuses (exit 2, no file) if the core "
            "is absent."
        ),
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT,
        help="where to write results JSON (default: bench/results.json)",
    )
    parser.add_argument(
        "--seeds",
        type=int,
        default=DEFAULT_SEED_COUNT,
        help="number of seeds to average over; must be >= 5 (default: 5)",
    )
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)  # argparse exits 2 on usage error

    if args.seeds < 5:
        parser.error("--seeds must be >= 5 (got %d)" % args.seeds)

    try:
        simulate, policies, scenarios = load_core()
    except ImportError as exc:
        print(
            "bench: refusing to run: simulation core unavailable "
            "(%s). No results file written; numbers are never "
            "fabricated." % exc,
            file=sys.stderr,
        )
        return 2

    seeds = [FIRST_SEED + i for i in range(args.seeds)]
    try:
        results = run_benchmark(simulate, policies, scenarios, seeds)
    except Exception as exc:  # simulation failure: no partial file
        print("bench: simulation failed: %s" % exc, file=sys.stderr)
        return 1

    payload = {
        "benchmark": "semaphore-protocol",
        "kind": "simulation",
        "note": (
            "Simulated results under the model in SPEC.md; not field "
            "measurements. All policies x scenarios reported, "
            "including cells where flags lose."
        ),
        "seeds": seeds,
        "policies": policies,
        "scenarios": scenarios,
        "results": results,
    }
    try:
        write_results(args.output, payload)
    except OSError as exc:
        print("bench: could not write results: %s" % exc, file=sys.stderr)
        return 1

    print(
        "bench: %d policies x %d scenarios x %d seeds -> %s"
        % (len(policies), len(scenarios), len(seeds), args.output)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

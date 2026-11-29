"""Regression guard: rule quality on the (development) benchmark must not silently degrade."""

import importlib.util
from pathlib import Path

BENCH = Path(__file__).resolve().parents[1] / "benchmarks" / "run_benchmark.py"


def test_benchmark_micro_f1_does_not_regress():
    spec = importlib.util.spec_from_file_location("run_benchmark", BENCH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    stats, _ = module.run()
    total = sum(stats.values(), __import__("collections").Counter())
    _p, _r, f1 = module.prf(total)
    assert f1 >= 0.85

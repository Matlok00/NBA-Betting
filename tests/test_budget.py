import time

from engine.budget import run_within_budget


def test_fast_jobs_return_results_and_timings():
    results, errors, timings = run_within_budget({"a": lambda: 1, "b": lambda: 2}, budget_seconds=5)
    assert results == {"a": 1, "b": 2}
    assert errors == {}
    assert set(timings) == {"a", "b"}


def test_slow_job_is_reported_and_does_not_block_past_the_budget():
    started = time.monotonic()
    results, errors, _ = run_within_budget(
        {"fast": lambda: "ok", "slow": lambda: time.sleep(3) or "late"}, budget_seconds=0.3)
    assert time.monotonic() - started < 2.0          # did not wait for the slow job
    assert results == {"fast": "ok"}                  # nothing invented for the slow one
    assert "limicie" in errors["slow"]


def test_jobs_run_concurrently_not_serially():
    started = time.monotonic()
    results, errors, _ = run_within_budget({f"j{i}": (lambda: time.sleep(0.4) or 1) for i in range(4)},
                                           budget_seconds=5)
    assert len(results) == 4 and not errors
    assert time.monotonic() - started < 1.2           # 4 x 0.4 s serially would be 1.6 s


def test_exception_in_one_job_does_not_affect_others():
    def boom():
        raise RuntimeError("NBA Stats down")
    results, errors, timings = run_within_budget({"ok": lambda: 1, "bad": boom}, budget_seconds=5)
    assert results == {"ok": 1}
    assert errors == {"bad": "RuntimeError: NBA Stats down"}
    assert "bad" in timings


def test_no_jobs():
    assert run_within_budget({}, budget_seconds=1) == ({}, {}, {})

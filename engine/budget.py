"""Run slow provider calls in parallel under one shared time budget.

NBA Stats is frequently slow or unreachable from cloud hosts, and each of its calls can
retry for minutes. Run serially, a few of them make a scan appear to hang. Here they
run concurrently and the caller waits at most ``budget_seconds`` in total. A call that
misses the budget is reported as an error and the scan continues without that data
(nothing is invented in its place). The abandoned call keeps running in its thread, so a
cached provider function can still fill its cache and make the next attempt instant.
"""
import time
from concurrent.futures import ThreadPoolExecutor, wait


def run_within_budget(jobs, budget_seconds):
    """Run ``jobs`` (``{label: zero-argument callable}``) concurrently.

    Returns ``(results, errors, timings)``:
      results - ``{label: return value}`` for calls that finished in time without error
      errors  - ``{label: message}`` for calls that raised or missed the budget
      timings - ``{label: seconds}`` for calls that finished (successfully or not)
    """
    results, errors, timings = {}, {}, {}
    if not jobs:
        return results, errors, timings

    def timed(label, fn):
        started = time.monotonic()
        try:
            return fn()
        finally:
            timings[label] = round(time.monotonic() - started, 1)

    pool = ThreadPoolExecutor(max_workers=len(jobs))
    try:
        futures = {label: pool.submit(timed, label, fn) for label, fn in jobs.items()}
        wait(list(futures.values()), timeout=budget_seconds)
        for label, future in futures.items():
            if not future.done():
                errors[label] = (f"brak odpowiedzi w limicie {budget_seconds:g} s "
                                 "(pobieranie może trwać w tle — spróbuj ponownie za chwilę)")
                continue
            try:
                results[label] = future.result()
            except Exception as exc:
                errors[label] = f"{type(exc).__name__}: {exc}"
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return results, errors, timings

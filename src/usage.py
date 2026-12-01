"""Token + dollar accounting for a run.

Every Claude response's `usage` is added to one process-wide tracker. After
each call a machine-readable `@@USAGE@@ {...}` line is printed (the macOS app
reads it to show live cost), and at the end of a run - finished, failed or
cancelled - one record is appended to `<output root>/usage_log.jsonl`.

Prices are USD per 1M tokens (Anthropic first-party API, 2026-11). They are
an estimate: check the Anthropic Console for the authoritative bill.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

# model: (input, output, cache_write, cache_read), plus an optional
# long-prompt tier (threshold tokens, prices) for models that have one.
PRICES = {
    "claude-haiku-5-5": {"base": (0.10, 0.50, 0.125, 0.01),
                         "long": (100_000, (0.50, 2.50, 0.625, 0.05))},
    "claude-sonnet-5-5": {"base": (2.00, 10.00, 2.50, 0.10)},
    "claude-opus-5-5": {"base": (4.00, 20.00, 5.00, 0.20)},
}
# Unknown model -> price it like Opus so the estimate errs high, not low.
_FALLBACK = PRICES["claude-opus-5-5"]


def call_cost(model: str, inp: int, out: int, cache_write: int, cache_read: int) -> float:
    table = PRICES.get(model, _FALLBACK)
    p_in, p_out, p_cw, p_cr = table["base"]
    long = table.get("long")
    if long and inp + cache_write + cache_read > long[0]:
        p_in, p_out, p_cw, p_cr = long[1]
    return (inp * p_in + out * p_out + cache_write * p_cw + cache_read * p_cr) / 1_000_000


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    cost_usd: float = 0.0
    # per-chapter cost, filled in by the pipeline
    units: dict = field(default_factory=dict)


TOTAL = Usage()
# Chapters run in parallel threads: each thread names its own chapter, and
# the shared total is only touched under the lock.
_lock = threading.Lock()
_local = threading.local()


def set_unit(name: Optional[str]) -> None:
    _local.unit = name


def record(model: str, usage) -> None:
    """Add one API response's `usage` to the run total."""
    if usage is None:
        return
    inp = getattr(usage, "input_tokens", 0) or 0
    out = getattr(usage, "output_tokens", 0) or 0
    cw = getattr(usage, "cache_creation_input_tokens", 0) or 0
    cr = getattr(usage, "cache_read_input_tokens", 0) or 0
    cost = call_cost(model, inp, out, cw, cr)
    unit = getattr(_local, "unit", None)

    with _lock:
        _add(inp, out, cw, cr, cost, unit)


def _add(inp: int, out: int, cw: int, cr: int, cost: float, unit: Optional[str]) -> None:
    TOTAL.calls += 1
    TOTAL.input_tokens += inp
    TOTAL.output_tokens += out
    TOTAL.cache_write_tokens += cw
    TOTAL.cache_read_tokens += cr
    TOTAL.cost_usd += cost
    if unit:
        TOTAL.units[unit] = TOTAL.units.get(unit, 0.0) + cost

    # One write per line, untagged (not src/log.py's "[n] " prefix), so the
    # app can spot it at the start of a line even while chapters run in parallel.
    sys.stdout.write("@@USAGE@@ " + json.dumps({"cost_usd": round(TOTAL.cost_usd, 6), "calls": TOTAL.calls,
                                                "input": TOTAL.input_tokens, "output": TOTAL.output_tokens,
                                                "cache_write": TOTAL.cache_write_tokens,
                                                "cache_read": TOTAL.cache_read_tokens}) + "\n")
    sys.stdout.flush()


def write_log(log_path: Path, *, course: str, course_dir: str, model: str, status: str,
              started: float, pdf: Optional[str]) -> None:
    """Append this run's totals as one JSON line."""
    if TOTAL.calls == 0:
        return  # nothing was sent to Claude (fully cached, or failed before the first call)
    entry = {
        "date": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(started)),
        "course": course,
        "course_dir": course_dir,
        "model": model,
        "status": status,
        "duration_s": round(time.time() - started),
        "pdf": pdf,
        **{k: (round(v, 6) if isinstance(v, float) else v) for k, v in asdict(TOTAL).items()},
    }
    entry["units"] = {k: round(v, 6) for k, v in TOTAL.units.items()}
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    print(f"Cost: ${TOTAL.cost_usd:.4f} ({TOTAL.calls} API calls) - logged to {log_path}")

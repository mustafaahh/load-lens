from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from random import Random
from typing import Any

# 2.5% stddev puts ~95% (2-sigma) of samples within +/-5% while keeping outliers <10%.
_NOISE_STDDEV = 0.025

_DEFAULT_PARAMS: dict[str, dict[str, int | float]] = {
    "constant": {"rate": 240},
    "ramp": {"start_rate": 80, "end_rate": 500, "duration_s": 120},
    "spike": {
        "base_rate": 200,
        "peak_rate": 540,
        "spike_at_s": 20,
        "spike_len_s": 8,
        "repeat_every_s": 40,
    },
    "wave": {"base_rate": 260, "amplitude": 150, "period_s": 36},
}


def default_params(pattern: str) -> dict[str, int | float]:
    """Return a fresh dict of default traffic parameters for the given pattern."""
    if pattern not in _DEFAULT_PARAMS:
        valid = ", ".join(_DEFAULT_PARAMS)
        raise ValueError(f"Unknown traffic pattern {pattern!r}. Must be one of: {valid}.")
    return dict(_DEFAULT_PARAMS[pattern])


def _constant_rate(params: Mapping[str, Any], _t: int) -> float:
    return float(params["rate"])


def _ramp_rate(params: Mapping[str, Any], t: int) -> float:
    start_rate = float(params["start_rate"])
    end_rate = float(params["end_rate"])
    duration_s = float(params["duration_s"])
    if t <= 0:
        return start_rate
    if duration_s <= 0:
        return end_rate
    progress = min(1.0, t / duration_s)
    return start_rate + (end_rate - start_rate) * progress


def _spike_rate(params: Mapping[str, Any], t: int) -> float:
    base_rate = float(params["base_rate"])
    peak_rate = float(params["peak_rate"])
    spike_at_s = int(params["spike_at_s"])
    spike_len_s = int(params["spike_len_s"])
    repeat_every_s = int(params["repeat_every_s"])

    if t < spike_at_s or spike_len_s <= 0:
        return base_rate

    elapsed = t - spike_at_s
    in_spike = (
        elapsed < spike_len_s
        if repeat_every_s <= 0
        else (elapsed % repeat_every_s) < spike_len_s
    )
    return peak_rate if in_spike else base_rate


def _wave_rate(params: Mapping[str, Any], t: int) -> float:
    base_rate = float(params["base_rate"])
    amplitude = float(params["amplitude"])
    period_s = float(params["period_s"])
    if period_s <= 0:
        raise ValueError(f"period_s must be positive, got {period_s}.")
    angle = 2.0 * math.pi * t / period_s
    return base_rate + amplitude * math.sin(angle)


_RATE_FNS: dict[str, Callable[[Mapping[str, Any], int], float]] = {
    "constant": _constant_rate,
    "ramp": _ramp_rate,
    "spike": _spike_rate,
    "wave": _wave_rate,
}


def offered_requests(
    pattern: str,
    params: Mapping[str, Any],
    t: int,
    rng: Random,
) -> int:
    """Compute the number of requests arriving during second t with Gaussian noise."""
    resolved = default_params(pattern)
    resolved.update(params)
    base = max(0.0, _RATE_FNS[pattern](resolved, t))
    noisy = base * (1.0 + rng.gauss(0.0, _NOISE_STDDEV))
    return max(0, round(noisy))


def generate_client_ip(rng: Random) -> str:
    """Generate a deterministic private IPv4 client address from rng."""
    return f"10.0.{rng.randint(0, 255)}.{rng.randint(1, 254)}"

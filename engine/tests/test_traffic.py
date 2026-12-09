from __future__ import annotations

from random import Random

import pytest

from loadlens.traffic import default_params, generate_client_ip, offered_requests


@pytest.mark.parametrize("pattern", ["constant", "ramp", "spike", "wave"])
def test_same_seed_produces_identical_output(pattern: str) -> None:
    params = default_params(pattern)
    rng_a = Random(42)
    rng_b = Random(42)

    seq_a = [offered_requests(pattern, params, t, rng_a) for t in range(30)]
    seq_b = [offered_requests(pattern, params, t, rng_b) for t in range(30)]

    assert seq_a == seq_b
    assert [generate_client_ip(rng_a) for _ in range(10)] == [
        generate_client_ip(rng_b) for _ in range(10)
    ]


def test_constant_within_10_percent_of_rate() -> None:
    params = default_params("constant")
    rate = params["rate"]
    rng = Random(7)

    samples = [offered_requests("constant", params, t, rng) for t in range(60)]

    assert all(0.9 * rate <= value <= 1.1 * rate for value in samples)


def test_ramp_is_increasing_then_holds_at_end_rate() -> None:
    params = default_params("ramp")
    rng = Random(11)

    early = [offered_requests("ramp", params, t, rng) for t in range(0, 10)]
    mid = [offered_requests("ramp", params, t, rng) for t in range(55, 65)]
    end = [offered_requests("ramp", params, t, rng) for t in range(115, 125)]
    plateau = [offered_requests("ramp", params, t, rng) for t in range(130, 150)]

    avg_early = sum(early) / len(early)
    avg_mid = sum(mid) / len(mid)
    avg_end = sum(end) / len(end)
    avg_plateau = sum(plateau) / len(plateau)

    assert avg_early < avg_mid < avg_end
    assert 450 <= avg_plateau <= 550


def test_spike_peak_greater_than_base_and_repeats() -> None:
    params = default_params("spike")
    rng = Random(19)

    values = [offered_requests("spike", params, t, rng) for t in range(80)]
    base_before = values[0:20]
    first_spike = values[20:28]
    base_between = values[28:60]
    second_spike = values[60:68]

    assert max(base_before) < min(first_spike)
    assert max(base_between) < min(second_spike)
    assert sum(first_spike) / len(first_spike) > 450


def test_spike_with_repeat_zero_occurs_once() -> None:
    params = default_params("spike")
    params["repeat_every_s"] = 0
    rng = Random(23)

    values = [offered_requests("spike", params, t, rng) for t in range(80)]

    assert min(values[20:28]) > 450
    assert max(values[60:68]) < 250


def test_wave_oscillates_around_base() -> None:
    params = default_params("wave")
    base = params["base_rate"]
    rng = Random(31)

    values = [offered_requests("wave", params, t, rng) for t in range(36)]
    peak = values[9]
    trough = values[27]
    mean = sum(values) / len(values)

    assert peak > base + 100
    assert trough < base - 100
    assert 0.9 * base <= mean <= 1.1 * base


def test_offered_requests_never_negative() -> None:
    rng = Random(5)
    params = {"base_rate": 10, "amplitude": 50, "period_s": 12}

    values = [offered_requests("wave", params, t, rng) for t in range(24)]

    assert all(value >= 0 for value in values)


def test_default_params_and_validation() -> None:
    assert default_params("constant") == {"rate": 240}
    assert default_params("ramp") == {
        "start_rate": 80,
        "end_rate": 500,
        "duration_s": 120,
    }
    assert default_params("spike") == {
        "base_rate": 200,
        "peak_rate": 540,
        "spike_at_s": 20,
        "spike_len_s": 8,
        "repeat_every_s": 40,
    }
    assert default_params("wave") == {
        "base_rate": 260,
        "amplitude": 150,
        "period_s": 36,
    }

    with pytest.raises(ValueError, match="pattern"):
        default_params("unknown")

    with pytest.raises(ValueError, match="pattern"):
        offered_requests("unknown", {}, 0, Random(1))

    with pytest.raises(ValueError, match="period_s"):
        offered_requests("wave", {"period_s": 0}, 0, Random(1))


def test_generate_client_ip_format() -> None:
    rng = Random(99)
    ips = [generate_client_ip(rng) for _ in range(20)]

    for ip in ips:
        parts = ip.split(".")
        assert len(parts) == 4
        assert parts[0] == "10"
        assert parts[1] == "0"
        assert 0 <= int(parts[2]) <= 255
        assert 1 <= int(parts[3]) <= 254

    assert len(set(ips)) > 1

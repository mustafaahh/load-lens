from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from random import Random

import pytest

from loadlens.algorithms import (
    Balancer,
    LeastConnections,
    RandomBalancer,
    RoundRobin,
    StickyBalancer,
    WeightedRoundRobin,
    make_balancer,
)


@dataclass
class FakeServer:
    id: str
    weight: int = 1
    capacity_rps: float = 100.0
    active_connections: int = 0


@dataclass
class FakeRequest:
    client_ip: str


def _make_servers(weights: tuple[int, ...] = (1, 1, 1)) -> list[FakeServer]:
    return [
        FakeServer(id=f"s{i + 1}", weight=weight)
        for i, weight in enumerate(weights)
    ]


def test_round_robin_even_distribution_over_6000_picks() -> None:
    servers = _make_servers((1, 1, 1))
    balancer = make_balancer("round_robin", Random(1))
    req = FakeRequest(client_ip="10.0.0.1")

    counts = Counter(balancer.choose(servers, req) for _ in range(6000))

    assert counts == {0: 2000, 1: 2000, 2: 2000}


def test_weighted_round_robin_distribution_and_smoothness() -> None:
    servers = _make_servers((3, 2, 1))
    balancer = make_balancer("weighted_round_robin", Random(1))
    req = FakeRequest(client_ip="10.0.0.1")

    first_cycle = [balancer.choose(servers, req) for _ in range(6)]
    assert first_cycle == [0, 1, 0, 2, 1, 0]

    balancer.reset()
    counts = Counter(balancer.choose(servers, req) for _ in range(6000))
    assert counts == {0: 3000, 1: 2000, 2: 1000}


def test_least_connections_picks_lowest_and_breaks_ties_by_lowest_index() -> None:
    servers = [
        FakeServer(id="s1", active_connections=5),
        FakeServer(id="s2", active_connections=2),
        FakeServer(id="s3", active_connections=2),
        FakeServer(id="s4", active_connections=8),
    ]
    balancer = make_balancer("least_connections", Random(1))
    req = FakeRequest(client_ip="10.0.0.1")

    assert balancer.choose(servers, req) == 1

    servers[1].active_connections = 4
    assert balancer.choose(servers, req) == 2


def test_random_balancer_within_10_percent_over_6000_picks() -> None:
    servers = _make_servers((1, 1, 1))
    balancer = make_balancer("random", Random(42))
    req = FakeRequest(client_ip="10.0.0.1")

    counts = Counter(balancer.choose(servers, req) for _ in range(6000))

    assert sum(counts.values()) == 6000
    for index in range(3):
        assert 1800 <= counts[index] <= 2200


def test_sticky_keeps_client_on_one_server_and_fails_over() -> None:
    servers = _make_servers((1, 1, 1))
    balancer = StickyBalancer(RoundRobin())
    client_a = FakeRequest(client_ip="10.0.1.10")
    client_b = FakeRequest(client_ip="10.0.1.11")

    first_a = balancer.choose(servers, client_a)
    first_b = balancer.choose(servers, client_b)
    assert first_a == 0
    assert first_b == 1

    # Client A stays pinned to s1 across repeated picks.
    for _ in range(10):
        assert balancer.choose(servers, client_a) == 0

    # Remove s1; client A must fail over cleanly to a remaining candidate.
    remaining = servers[1:]
    failover_idx = balancer.choose(remaining, client_a)
    failover_id = remaining[failover_idx].id
    assert failover_id in {"s2", "s3"}

    for _ in range(5):
        chosen = balancer.choose(remaining, client_a)
        assert remaining[chosen].id == failover_id


@pytest.mark.parametrize("algorithm_id", ["round_robin", "weighted_round_robin", "least_connections", "random"])
@pytest.mark.parametrize("sticky", [False, True])
def test_candidate_list_changes_do_not_crash(algorithm_id: str, sticky: bool) -> None:
    balancer = make_balancer(algorithm_id, Random(7), sticky=sticky)
    req = FakeRequest(client_ip="10.0.5.5")

    servers = _make_servers((3, 2, 1))
    for _ in range(5):
        idx = balancer.choose(servers, req)
        assert 0 <= idx < len(servers)

    # Remove a server from the middle.
    shrunk = [servers[0], servers[2]]
    for _ in range(5):
        idx = balancer.choose(shrunk, req)
        assert 0 <= idx < len(shrunk)

    # Add two new servers.
    expanded = shrunk + [
        FakeServer(id="s4", weight=2, active_connections=1),
        FakeServer(id="s5", weight=4, active_connections=0),
    ]
    for _ in range(10):
        idx = balancer.choose(expanded, req)
        assert 0 <= idx < len(expanded)

    # Shrink down to a single server.
    single = [expanded[-1]]
    assert balancer.choose(single, req) == 0


def test_reset_restores_initial_state() -> None:
    servers = _make_servers((3, 2, 1))
    req = FakeRequest(client_ip="10.0.2.3")

    rr = RoundRobin()
    assert rr.choose(servers, req) == 0
    assert rr.choose(servers, req) == 1
    rr.reset()
    assert rr.choose(servers, req) == 0

    wrr = WeightedRoundRobin()
    first = [wrr.choose(servers, req) for _ in range(3)]
    wrr.reset()
    after_reset = [wrr.choose(servers, req) for _ in range(3)]
    assert first == after_reset

    sticky = StickyBalancer(RoundRobin())
    assert sticky.choose(servers, req) == 0
    sticky.reset()
    assert sticky.choose(servers, FakeRequest(client_ip="10.0.9.9")) == 0
    assert sticky.choose(servers, req) == 1


def test_make_balancer_types_and_validation() -> None:
    rng = Random(123)
    assert isinstance(make_balancer("round_robin", rng), RoundRobin)
    assert isinstance(make_balancer("weighted_round_robin", rng), WeightedRoundRobin)
    assert isinstance(make_balancer("least_connections", rng), LeastConnections)
    assert isinstance(make_balancer("random", rng), RandomBalancer)

    sticky_rr = make_balancer("round_robin", rng, sticky=True)
    assert isinstance(sticky_rr, StickyBalancer)
    assert isinstance(sticky_rr, Balancer)

    with pytest.raises(ValueError, match="algorithm_id"):
        make_balancer("ip_hash", rng)


def test_empty_candidates_raises_value_error() -> None:
    req = FakeRequest(client_ip="10.0.0.1")
    for algo in ("round_robin", "weighted_round_robin", "least_connections", "random"):
        balancer = make_balancer(algo, Random(1))
        with pytest.raises(ValueError, match="empty"):
            balancer.choose([], req)

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from random import Random
from typing import Protocol

from loadlens.models import VALID_ALGORITHMS


class ServerCandidate(Protocol):
    """Minimal server view required by load balancing algorithms."""

    id: str
    weight: int
    capacity_rps: float
    active_connections: int


class RequestContext(Protocol):
    """Minimal request view required by load balancing algorithms."""

    client_ip: str


def _ensure_candidates(candidates: Sequence[ServerCandidate]) -> None:
    if not candidates:
        raise ValueError("Cannot choose a server from an empty candidate list.")


class Balancer(ABC):
    """Abstract base class for load balancing algorithms."""

    @abstractmethod
    def choose(
        self,
        candidates: Sequence[ServerCandidate],
        request: RequestContext | None = None,
    ) -> int:
        """Select a candidate server and return its index in candidates."""

    @abstractmethod
    def reset(self) -> None:
        """Reset any internal state held by the balancer."""


class RoundRobin(Balancer):
    """Cycles sequentially through available candidates."""

    def __init__(self) -> None:
        self._counter = 0

    def choose(
        self,
        candidates: Sequence[ServerCandidate],
        request: RequestContext | None = None,
    ) -> int:
        _ensure_candidates(candidates)
        index = self._counter % len(candidates)
        self._counter += 1
        return index

    def reset(self) -> None:
        self._counter = 0


class WeightedRoundRobin(Balancer):
    """Smooth weighted round robin (Nginx-style) keyed by server id."""

    def __init__(self) -> None:
        self._current_weights: dict[str, int] = {}

    def choose(
        self,
        candidates: Sequence[ServerCandidate],
        request: RequestContext | None = None,
    ) -> int:
        _ensure_candidates(candidates)
        # Prune servers no longer present so removed nodes do not retain stale state.
        active_ids = {server.id for server in candidates}
        self._current_weights = {
            server_id: weight
            for server_id, weight in self._current_weights.items()
            if server_id in active_ids
        }

        total_weight = 0
        for server in candidates:
            server_weight = max(0, server.weight)
            total_weight += server_weight
            self._current_weights[server.id] = (
                self._current_weights.get(server.id, 0) + server_weight
            )

        best_index = max(
            range(len(candidates)),
            key=lambda i: self._current_weights[candidates[i].id],
        )
        chosen_id = candidates[best_index].id
        self._current_weights[chosen_id] -= total_weight
        return best_index

    def reset(self) -> None:
        self._current_weights.clear()


class LeastConnections(Balancer):
    """Selects the candidate with the fewest active connections (ties -> lowest index)."""

    def choose(
        self,
        candidates: Sequence[ServerCandidate],
        request: RequestContext | None = None,
    ) -> int:
        _ensure_candidates(candidates)
        return min(
            range(len(candidates)),
            key=lambda i: candidates[i].active_connections,
        )

    def reset(self) -> None:
        return None


class RandomBalancer(Balancer):
    """Selects a candidate uniformly at random using a seeded Random instance."""

    def __init__(self, rng: Random) -> None:
        self._rng = rng

    def choose(
        self,
        candidates: Sequence[ServerCandidate],
        request: RequestContext | None = None,
    ) -> int:
        _ensure_candidates(candidates)
        return self._rng.randrange(len(candidates))

    def reset(self) -> None:
        return None


class StickyBalancer(Balancer):
    """Wrapper that pins client_ip to a server_id while that server remains healthy."""

    def __init__(self, wrapped: Balancer) -> None:
        self._wrapped = wrapped
        self._sessions: dict[str, str] = {}

    def choose(
        self,
        candidates: Sequence[ServerCandidate],
        request: RequestContext | None = None,
    ) -> int:
        _ensure_candidates(candidates)
        client_ip = request.client_ip if request is not None else None
        if client_ip is not None and client_ip in self._sessions:
            pinned_id = self._sessions[client_ip]
            for index, server in enumerate(candidates):
                if server.id == pinned_id:
                    return index

        chosen_index = self._wrapped.choose(candidates, request)
        if client_ip is not None:
            self._sessions[client_ip] = candidates[chosen_index].id
        return chosen_index

    def reset(self) -> None:
        self._sessions.clear()
        self._wrapped.reset()


_BALANCER_BUILDERS: dict[str, Callable[[Random], Balancer]] = {
    "round_robin": lambda _rng: RoundRobin(),
    "weighted_round_robin": lambda _rng: WeightedRoundRobin(),
    "least_connections": lambda _rng: LeastConnections(),
    "random": lambda rng: RandomBalancer(rng),
}


def make_balancer(
    algorithm_id: str,
    rng: Random,
    sticky: bool = False,
) -> Balancer:
    """Create a Balancer instance for algorithm_id, optionally wrapped with StickyBalancer."""
    if algorithm_id not in _BALANCER_BUILDERS:
        valid = ", ".join(VALID_ALGORITHMS)
        raise ValueError(
            f"Unknown algorithm_id {algorithm_id!r}. Must be one of: {valid}."
        )
    balancer = _BALANCER_BUILDERS[algorithm_id](rng)
    return StickyBalancer(balancer) if sticky else balancer

from __future__ import annotations

import copy
import math
from collections import defaultdict, deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from random import Random
from typing import Any

from loadlens.algorithms import Balancer, make_balancer
from loadlens.models import (
    VALID_ALGORITHMS,
    VALID_PATTERNS,
    FailureEvent,
    Scenario,
    ServerConfig,
    ServerStat,
    StepResult,
)
from loadlens.traffic import generate_client_ip, offered_requests

_MAX_SAMPLE_REQUESTS = 5
_JITTER_FRACTION = 0.03
_AUTOSCALE_WINDOW_S = 3


@dataclass
class _IncomingRequest:
    request_id: str
    client_ip: str


@dataclass
class _QueuedRequest:
    request_id: str
    client_ip: str
    position_in_queue: int


@dataclass
class _ServerState:
    config: ServerConfig
    capacity_rps: float
    actually_up: bool = True
    healthy: bool = True
    draining: bool = False
    consecutive_failures: int = 0
    next_check_t: int | None = None
    process_budget: float = 0.0
    assigned_this_step: int = 0
    queue: deque[_QueuedRequest] = field(default_factory=deque)

    @property
    def id(self) -> str:
        return self.config.id

    @property
    def name(self) -> str:
        return self.config.name

    @property
    def weight(self) -> int:
        return self.config.weight

    @property
    def base_latency_ms(self) -> float:
        return self.config.base_latency_ms

    @property
    def max_queue_seconds(self) -> float:
        return self.config.max_queue_seconds

    @property
    def active_connections(self) -> int:
        return len(self.queue) + self.assigned_this_step


def _nearest_rank(sorted_values: list[float], percentile: float) -> float:
    """Compute the nearest-rank percentile on an already-sorted list of values."""
    if not sorted_values:
        return 0.0
    rank = math.ceil((percentile / 100.0) * len(sorted_values))
    index = max(0, min(len(sorted_values) - 1, rank - 1))
    return sorted_values[index]


class Simulation:
    """Discrete 1-second-step load balancer simulator."""

    def __init__(self, scenario: Scenario) -> None:
        self._scenario = scenario
        self._rng = Random(scenario.seed)
        self._t = 0
        self._next_request_id = 1

        self._algorithm = scenario.algorithm
        self._pattern = scenario.pattern
        self._pattern_params: dict[str, Any] = copy.deepcopy(scenario.pattern_params)
        self._health_interval_s = scenario.health_interval_s
        self._health_threshold = scenario.health_threshold
        self._sticky_sessions = scenario.sticky_sessions

        self._balancer: Balancer = make_balancer(
            self._algorithm,
            self._rng,
            sticky=self._sticky_sessions,
        )
        self._servers: list[_ServerState] = [
            _ServerState(config=copy.deepcopy(srv), capacity_rps=srv.capacity_rps)
            for srv in scenario.servers
        ]

        self._scheduled_failures: dict[int, list[FailureEvent]] = defaultdict(list)
        for event in scenario.failures:
            self._scheduled_failures[event.at_s].append(copy.deepcopy(event))

        self._pending_failures: list[FailureEvent] = []
        self._pending_events: list[str] = []

        self._autoscale = copy.deepcopy(scenario.autoscale)
        self._util_history: deque[float] = deque(maxlen=_AUTOSCALE_WINDOW_S)
        self._last_scale_t: int | None = None
        self._next_autoscale_num = self._initial_autoscale_number(scenario.servers)

    @property
    def t(self) -> int:
        """Current simulation step second (next step to execute)."""
        return self._t

    def inject_failure(
        self,
        server_id: str,
        kind: str,
        factor: float = 0.5,
    ) -> None:
        """Queue a failure event to take effect on the next simulation step."""
        if self._find_server(server_id) is None:
            raise ValueError(f"Unknown server_id {server_id!r}.")
        event = FailureEvent(
            at_s=self._t,
            server_id=server_id,
            kind=kind,
            factor=factor,
        )
        self._pending_failures.append(event)

    def set_algorithm(self, algorithm_id: str) -> None:
        """Switch the active load balancing algorithm cleanly."""
        if algorithm_id not in VALID_ALGORITHMS:
            valid = ", ".join(VALID_ALGORITHMS)
            raise ValueError(
                f"Invalid algorithm {algorithm_id!r}. Must be one of: {valid}."
            )
        self._algorithm = algorithm_id
        self._balancer = make_balancer(
            algorithm_id,
            self._rng,
            sticky=self._sticky_sessions,
        )
        self._pending_events.append(f"Algorithm changed to {algorithm_id}")

    def add_server(self, config: ServerConfig) -> None:
        """Add a new backend server to the pool."""
        if self._find_server(config.id) is not None:
            raise ValueError(f"Server id {config.id!r} already exists.")
        copied = copy.deepcopy(config)
        self._servers.append(
            _ServerState(config=copied, capacity_rps=copied.capacity_rps)
        )
        self._pending_events.append(f"Added server {copied.id}")

    def remove_server(self, server_id: str) -> None:
        """Remove a backend server from the pool."""
        for index, server in enumerate(self._servers):
            if server.id == server_id:
                self._servers.pop(index)
                self._pending_events.append(f"Removed server {server_id}")
                return
        raise ValueError(f"Unknown server_id {server_id!r}.")

    def set_pattern(self, pattern: str, params: Mapping[str, Any]) -> None:
        """Change the active traffic pattern and its parameters."""
        if pattern not in VALID_PATTERNS:
            valid = ", ".join(VALID_PATTERNS)
            raise ValueError(
                f"Invalid pattern {pattern!r}. Must be one of: {valid}."
            )
        self._pattern = pattern
        self._pattern_params = copy.deepcopy(dict(params))
        self._pending_events.append(f"Traffic pattern changed to {pattern}")

    def run(self) -> list[StepResult]:
        """Advance the simulation until duration_s and return all StepResults."""
        results: list[StepResult] = []
        while self._t < self._scenario.duration_s:
            results.append(self.step())
        return results

    def step(self) -> StepResult:
        """Advance the simulation by one second and return its StepResult."""
        current_t = self._t
        events = list(self._pending_events)
        self._pending_events.clear()

        for server in self._servers:
            server.assigned_this_step = 0

        arrivals = offered_requests(
            self._pattern,
            self._pattern_params,
            current_t,
            self._rng,
        )
        requests = self._generate_requests(arrivals)

        dropped_from_crashes = self._apply_failures(current_t, events)
        self._run_health_checks(current_t, events)
        self._apply_autoscale(current_t, events)

        assigned_map, routing_failures = self._route_requests(requests)
        served_records, queue_drops = self._process_all_servers(assigned_map)
        self._record_utilization()
        self._remove_drained_servers(events)

        total_dropped = dropped_from_crashes + routing_failures + queue_drops
        total_errors = routing_failures + queue_drops + dropped_from_crashes
        if arrivals > 0:
            error_rate = min(1.0, total_errors / arrivals)
        else:
            error_rate = 1.0 if total_errors > 0 else 0.0

        latencies = sorted(rec[3] for rec in served_records)
        server_stats = self._build_server_stats(arrivals, served_records)
        sample_requests = [
            {
                "request_id": req_id,
                "client_ip": client_ip,
                "server_id": server_id,
                "latency_ms": round(latency_ms, 2),
            }
            for req_id, client_ip, server_id, latency_ms in served_records[
                :_MAX_SAMPLE_REQUESTS
            ]
        ]

        self._t += 1
        return StepResult(
            t=current_t,
            offered_rps=float(arrivals),
            served_rps=float(len(served_records)),
            dropped=total_dropped,
            error_rate=error_rate,
            p50_ms=_nearest_rank(latencies, 50.0),
            p95_ms=_nearest_rank(latencies, 95.0),
            p99_ms=_nearest_rank(latencies, 99.0),
            servers=server_stats,
            events=events,
            sample_requests=sample_requests,
        )

    def _find_server(self, server_id: str) -> _ServerState | None:
        for server in self._servers:
            if server.id == server_id:
                return server
        return None

    def _generate_requests(self, count: int) -> list[_IncomingRequest]:
        requests: list[_IncomingRequest] = []
        for _ in range(count):
            req = _IncomingRequest(
                request_id=f"req-{self._next_request_id}",
                client_ip=generate_client_ip(self._rng),
            )
            self._next_request_id += 1
            requests.append(req)
        return requests

    def _apply_failures(self, current_t: int, events: list[str]) -> int:
        due_events = list(self._scheduled_failures.get(current_t, ()))
        if self._pending_failures:
            due_events.extend(self._pending_failures)
            self._pending_failures.clear()

        dropped_from_crashes = 0
        for failure in due_events:
            server = self._find_server(failure.server_id)
            if server is None:
                continue
            if failure.kind == "down":
                dropped_from_crashes += self._mark_server_down(server, current_t, events)
            elif failure.kind == "restore":
                self._mark_server_restored(server, current_t, events)
            elif failure.kind == "slow":
                server.capacity_rps = max(0.0, server.capacity_rps * failure.factor)
                events.append(
                    f"Server {server.id} slowed to {server.capacity_rps:.1f} RPS"
                )
        return dropped_from_crashes

    def _mark_server_down(
        self,
        server: _ServerState,
        current_t: int,
        events: list[str],
    ) -> int:
        if server.actually_up:
            events.append(f"Server {server.id} went down")
        server.actually_up = False
        server.consecutive_failures = 0
        server.process_budget = 0.0
        if server.healthy:
            server.next_check_t = current_t + self._health_interval_s
        crashed_queued = len(server.queue)
        server.queue.clear()
        return crashed_queued

    def _mark_server_restored(
        self,
        server: _ServerState,
        current_t: int,
        events: list[str],
    ) -> None:
        was_down = not server.actually_up
        server.actually_up = True
        server.capacity_rps = server.config.capacity_rps
        server.consecutive_failures = 0
        if not server.healthy:
            server.next_check_t = current_t + self._health_interval_s
        if was_down:
            events.append(f"Server {server.id} restored")

    def _run_health_checks(self, current_t: int, events: list[str]) -> None:
        for server in self._servers:
            if server.next_check_t is None or current_t < server.next_check_t:
                continue
            if server.actually_up:
                server.consecutive_failures = 0
                if not server.healthy:
                    server.healthy = True
                    events.append(f"Server {server.id} recovered")
                server.next_check_t = None
                continue

            server.consecutive_failures += 1
            if server.healthy and server.consecutive_failures >= self._health_threshold:
                server.healthy = False
                server.next_check_t = None
                events.append(f"Balancer detected failure of {server.id}")
            else:
                server.next_check_t = current_t + self._health_interval_s

    def _route_requests(
        self,
        requests: list[_IncomingRequest],
    ) -> tuple[dict[str, list[_IncomingRequest]], int]:
        assigned_map: dict[str, list[_IncomingRequest]] = {
            server.id: [] for server in self._servers
        }
        healthy_servers = [
            server
            for server in self._servers
            if server.healthy and not server.draining
        ]
        if not healthy_servers:
            return assigned_map, len(requests)

        routing_failures = 0
        for req in requests:
            chosen_idx = self._balancer.choose(healthy_servers, req)
            chosen = healthy_servers[chosen_idx]
            chosen.assigned_this_step += 1
            if not chosen.actually_up:
                routing_failures += 1
            else:
                assigned_map[chosen.id].append(req)
        return assigned_map, routing_failures

    def _process_all_servers(
        self,
        assigned_map: dict[str, list[_IncomingRequest]],
    ) -> tuple[list[tuple[str, str, str, float]], int]:
        served_records: list[tuple[str, str, str, float]] = []
        total_queue_drops = 0
        for server in self._servers:
            if not server.actually_up:
                continue
            server_served, dropped = self._process_server(
                server,
                assigned_map[server.id],
            )
            served_records.extend(server_served)
            total_queue_drops += dropped
        return served_records, total_queue_drops

    def _process_server(
        self,
        server: _ServerState,
        arrivals: list[_IncomingRequest],
    ) -> tuple[list[tuple[str, str, str, float]], int]:
        utilization = (
            len(arrivals) / server.capacity_rps
            if server.capacity_rps > 0
            else 1.0
        )
        service_ms = server.base_latency_ms / (1.0 - min(utilization, 0.95))

        server.process_budget += server.capacity_rps
        can_process = int(server.process_budget)
        server.process_budget -= can_process

        served: list[tuple[str, str, str, float]] = []
        processed = 0

        while server.queue and processed < can_process:
            queued = server.queue.popleft()
            queue_wait_ms = (
                (queued.position_in_queue / server.capacity_rps) * 1000.0
                if server.capacity_rps > 0
                else 0.0
            )
            latency_ms = self._sample_latency(server, service_ms + queue_wait_ms)
            served.append((queued.request_id, queued.client_ip, server.id, latency_ms))
            processed += 1

        remaining_capacity = max(0, can_process - processed)
        for req in arrivals[:remaining_capacity]:
            latency_ms = self._sample_latency(server, service_ms)
            served.append((req.request_id, req.client_ip, server.id, latency_ms))

        max_queue = int(server.capacity_rps * server.max_queue_seconds)
        dropped = 0
        for req in arrivals[remaining_capacity:]:
            if len(server.queue) < max_queue:
                position = len(server.queue) + 1
                server.queue.append(
                    _QueuedRequest(
                        request_id=req.request_id,
                        client_ip=req.client_ip,
                        position_in_queue=position,
                    )
                )
            else:
                dropped += 1

        return served, dropped

    def _sample_latency(self, server: _ServerState, base_total_ms: float) -> float:
        jitter_ms = self._rng.gauss(0.0, _JITTER_FRACTION * server.base_latency_ms)
        return max(1.0, base_total_ms + jitter_ms)

    def _build_server_stats(
        self,
        offered: int,
        served_records: list[tuple[str, str, str, float]],
    ) -> list[ServerStat]:
        served_counts: dict[str, int] = defaultdict(int)
        for _, _, server_id, _ in served_records:
            served_counts[server_id] += 1

        stats: list[ServerStat] = []
        for server in self._servers:
            assigned_total = server.assigned_this_step
            utilization = (
                assigned_total / server.capacity_rps
                if server.actually_up and server.capacity_rps > 0
                else 0.0
            )
            traffic_share = assigned_total / offered if offered > 0 else 0.0
            stats.append(
                ServerStat(
                    server_id=server.id,
                    name=server.name,
                    healthy=server.healthy,
                    actually_up=server.actually_up,
                    utilization=utilization,
                    traffic_share=traffic_share,
                    active_connections=len(server.queue),
                    queue_length=len(server.queue),
                    requests_handled=served_counts[server.id],
                )
            )
        return stats

    @staticmethod
    def _initial_autoscale_number(servers: list[ServerConfig]) -> int:
        highest = len(servers)
        for srv in servers:
            suffix = ""
            for ch in reversed(srv.id):
                if ch.isdigit():
                    suffix = ch + suffix
                else:
                    break
            if suffix:
                highest = max(highest, int(suffix))
        return highest + 1

    def _next_server_id(self) -> str:
        while True:
            candidate = f"srv-{self._next_autoscale_num:02d}"
            self._next_autoscale_num += 1
            if self._find_server(candidate) is None:
                return candidate

    def _record_utilization(self) -> None:
        utils = [
            server.assigned_this_step / server.capacity_rps
            if server.actually_up and server.capacity_rps > 0
            else 0.0
            for server in self._servers
            if server.healthy and not server.draining
        ]
        if utils:
            self._util_history.append(sum(utils) / len(utils))

    def _apply_autoscale(self, current_t: int, events: list[str]) -> None:
        policy = self._autoscale
        if not policy.enabled or len(self._util_history) < _AUTOSCALE_WINDOW_S:
            return
        if (
            self._last_scale_t is not None
            and (current_t - self._last_scale_t) < policy.cooldown_s
        ):
            return

        avg_util = sum(self._util_history) / len(self._util_history)
        non_draining = [server for server in self._servers if not server.draining]

        if avg_util > policy.scale_up_util and len(self._servers) < policy.max_servers:
            tpl = policy.template
            new_id = self._next_server_id()
            config = ServerConfig(
                id=new_id,
                name=new_id,
                capacity_rps=tpl.capacity_rps,
                weight=tpl.weight,
                base_latency_ms=tpl.base_latency_ms,
                max_queue_seconds=tpl.max_queue_seconds,
            )
            self._servers.append(
                _ServerState(config=config, capacity_rps=config.capacity_rps)
            )
            self._last_scale_t = current_t
            events.append(f"Auto-scale up: added {new_id}")
        elif (
            avg_util < policy.scale_down_util
            and len(non_draining) > policy.min_servers
        ):
            target = non_draining[-1]
            target.draining = True
            self._last_scale_t = current_t
            events.append(f"Auto-scale down: draining {target.id}")

    def _remove_drained_servers(self, events: list[str]) -> None:
        remaining: list[_ServerState] = []
        for server in self._servers:
            if server.draining and len(server.queue) == 0:
                events.append(f"Auto-scale down: removed {server.id}")
            else:
                remaining.append(server)
        self._servers = remaining

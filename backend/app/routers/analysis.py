from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import threading
from collections import OrderedDict
from collections.abc import Callable
from typing import Any, TypeVar

from fastapi import APIRouter
from pydantic import BaseModel

from app.schemas import (
    CapacityRequest,
    CapacityResponse,
    CompareAlgorithmResult,
    CompareRequest,
    CompareResponse,
    RecommendRequest,
    RecommendResponse,
    SweepAlgorithmResult,
    SweepPointSchema,
    SweepRequest,
    SweepResponse,
)
from loadlens import analysis as engine_analysis
from loadlens.models import AutoscalePolicy, ServerConfig

router = APIRouter(prefix="/analysis", tags=["analysis"])

_CACHE_MAX_SIZE = 64
_T = TypeVar("_T")


class _AnalysisCache:
    """Small thread-safe LRU cache keyed by SHA-256 hash of canonical request payloads."""

    def __init__(self, max_size: int = _CACHE_MAX_SIZE) -> None:
        self._max_size = max_size
        self._store: OrderedDict[str, Any] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> Any | None:
        with self._lock:
            if key not in self._store:
                return None
            self._store.move_to_end(key)
            return copy.deepcopy(self._store[key])

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = copy.deepcopy(value)
            while len(self._store) > self._max_size:
                self._store.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()


analysis_cache = _AnalysisCache()


def _make_cache_key(endpoint: str, payload: BaseModel) -> str:
    canonical = json.dumps(
        payload.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(f"{endpoint}:{canonical}".encode("utf-8")).hexdigest()


async def _cached_thread_call(
    endpoint: str,
    payload: BaseModel,
    compute_fn: Callable[[], _T],
) -> _T:
    key = _make_cache_key(endpoint, payload)
    cached = analysis_cache.get(key)
    if cached is not None:
        return cached
    result = await asyncio.to_thread(compute_fn)
    analysis_cache.set(key, result)
    return result


def _run_compare(payload: CompareRequest) -> dict[str, Any]:
    scenario = payload.scenario.to_engine()
    summaries = engine_analysis.compare(scenario)
    results = {
        algo_id: CompareAlgorithmResult(
            summary=summary.to_dict(),
            sla_passed=summary.p95_ms <= payload.sla_p95_ms,
        ).model_dump()
        for algo_id, summary in summaries.items()
    }
    return CompareResponse(
        sla_p95_ms=payload.sla_p95_ms,
        results=results,
    ).model_dump()


def _run_sweep(payload: SweepRequest) -> dict[str, Any]:
    scenario = payload.scenario.to_engine()
    levels = payload.build_load_levels()
    sweep_map = engine_analysis.sweep(
        scenario,
        levels,
        seconds_per_level=payload.seconds_per_level,
    )
    results: dict[str, Any] = {}
    for algo_id, points in sweep_map.items():
        bp = engine_analysis.breaking_point(
            points,
            p95_limit_ms=payload.p95_limit_ms,
            error_limit=payload.error_limit,
        )
        results[algo_id] = SweepAlgorithmResult(
            points=[SweepPointSchema(**pt.to_dict()) for pt in points],
            breaking_point_rps=bp,
        ).model_dump()
    return SweepResponse(load_levels=levels, results=results).model_dump()


def _run_recommend(payload: RecommendRequest) -> dict[str, Any]:
    scenario = payload.scenario.to_engine()
    recommendation = engine_analysis.recommend(scenario, payload.goal)
    return recommendation.to_dict()


def _run_capacity(payload: CapacityRequest) -> dict[str, Any]:
    template = (
        ServerConfig.from_dict(payload.template.model_dump())
        if payload.template is not None
        else AutoscalePolicy().template
    )
    plan = engine_analysis.capacity_plan(
        payload.target_rps,
        template,
        target_utilization=payload.target_utilization,
    )
    return plan.to_dict()


@router.post("/compare", response_model=CompareResponse)
async def compare_algorithms(payload: CompareRequest) -> CompareResponse:
    """Compare all 4 load balancing algorithms on the scenario in a worker thread."""
    data = await _cached_thread_call("compare", payload, lambda: _run_compare(payload))
    return CompareResponse.model_validate(data)


@router.post("/sweep", response_model=SweepResponse)
async def sweep_loads(payload: SweepRequest) -> SweepResponse:
    """Sweep load levels (max 25) across all 4 algorithms and compute breaking points."""
    data = await _cached_thread_call("sweep", payload, lambda: _run_sweep(payload))
    return SweepResponse.model_validate(data)


@router.post("/recommend", response_model=RecommendResponse)
async def recommend_algorithm(payload: RecommendRequest) -> RecommendResponse:
    """Recommend the best algorithm for the requested goal."""
    data = await _cached_thread_call("recommend", payload, lambda: _run_recommend(payload))
    return RecommendResponse.model_validate(data)


@router.post("/capacity", response_model=CapacityResponse)
async def plan_capacity(payload: CapacityRequest) -> CapacityResponse:
    """Compute required server count for target_rps and optional template."""
    data = await _cached_thread_call("capacity", payload, lambda: _run_capacity(payload))
    return CapacityResponse.model_validate(data)

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.db import SessionLocal, create_tables, engine
from app.routers import (
    analysis_router,
    health_router,
    live_router,
    reports_router,
    realtest_router,
    runs_router,
    scenarios_router,
)
from app.runtime import RunManager
from app.seed import seed_default_scenarios


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Initialize tables, seed defaults, and clean up active runs on shutdown."""
    create_tables()
    with SessionLocal() as session:
        seed_default_scenarios(session)
    try:
        yield
    finally:
        await application.state.run_manager.shutdown()
        engine.dispose()


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.run_manager = RunManager()
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(health_router)
    application.include_router(scenarios_router)
    application.include_router(runs_router)
    application.include_router(live_router)
    application.include_router(analysis_router)
    application.include_router(reports_router)
    application.include_router(realtest_router)
    return application


app = create_app()

from app.routers.analysis import router as analysis_router
from app.routers.health import router as health_router
from app.routers.live import router as live_router
from app.routers.runs import router as runs_router
from app.routers.scenarios import router as scenarios_router

__all__ = [
    "analysis_router",
    "health_router",
    "live_router",
    "runs_router",
    "scenarios_router",
]

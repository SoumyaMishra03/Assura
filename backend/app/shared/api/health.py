"""Health endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response
from sqlalchemy import text

from app.shared.deps import DbSession

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def ready(request: Request, response: Response, session: DbSession) -> dict[str, object]:
    components: dict[str, str] = {"database": "ok", "storage": "ok"}

    try:
        session.execute(text("SELECT 1"))
    except Exception:
        components["database"] = "unavailable"

    try:
        request.app.state.storage.healthcheck()
    except Exception:
        components["storage"] = "unavailable"

    healthy = all(status == "ok" for status in components.values())
    if not healthy:
        response.status_code = 503
    return {"status": "ok" if healthy else "degraded", "components": components}

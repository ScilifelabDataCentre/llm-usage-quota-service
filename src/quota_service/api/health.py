"""Liveness endpoint."""

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Body returned by the liveness probe."""

    status: str


@router.get("/healthz")
async def healthz() -> HealthResponse:
    """Report that the process is up. Does not check dependencies (that is `/readyz`)."""
    return HealthResponse(status="ok")

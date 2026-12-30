"""Application factory.

Run with a single worker (counters live in memory):
    uvicorn --factory quota_service.main:create_app
"""

from importlib.metadata import version

from fastapi import FastAPI

from quota_service.api import health


def create_app() -> FastAPI:
    """Build and return the FastAPI application."""
    app = FastAPI(
        title="LLM Usage and Quota Service",
        version=version("llm-usage-quota-service"),
    )
    app.include_router(health.router)
    return app

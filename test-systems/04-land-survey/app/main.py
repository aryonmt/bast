"""FastAPI entry point for the land survey benchmark."""

from pathlib import Path

from fastapi import FastAPI

from app.db import initialize
from app.routers import auth, parcels, surveys


def create_app(db_path: Path | None = None) -> FastAPI:
    """Create an isolated app instance backed by SQLite."""
    selected_path = db_path or Path(__file__).parents[1] / "data" / "land_survey.db"
    initialize(selected_path)
    application = FastAPI(
        title="Dasht Land Survey Registry",
        version="1.0.0",
        description=(
            "Small synthetic parcel survey benchmark; use only in an isolated test network."
        ),
    )
    application.state.db_path = selected_path
    application.state.identity_tokens = {}
    application.include_router(auth.router)
    application.include_router(parcels.router)
    application.include_router(surveys.router)

    @application.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        """Report service readiness."""
        return {"status": "ok"}

    return application


_APP: FastAPI | None = None


def __getattr__(name: str) -> FastAPI:
    global _APP
    if name == "app":
        if _APP is None:
            _APP = create_app()
        return _APP
    raise AttributeError(name)

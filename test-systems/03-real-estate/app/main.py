"""FastAPI entry point for the real estate benchmark."""

from pathlib import Path

from fastapi import FastAPI

from app.db import initialize
from app.routers import auth, offers, properties, reports


def create_app(db_path: Path | None = None) -> FastAPI:
    """Create an isolated app instance backed by a SQLite file."""
    selected_path = db_path or Path(__file__).parents[1] / "data" / "real_estate.db"
    initialize(selected_path)
    application = FastAPI(
        title="Aban Property Exchange",
        version="1.0.0",
        description=(
            "Synthetic business-logic security benchmark; use only in an isolated test network."
        ),
    )
    application.state.db_path = selected_path
    application.state.identity_tokens = {}
    application.include_router(auth.router)
    application.include_router(properties.router)
    application.include_router(offers.router)
    application.include_router(reports.router)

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

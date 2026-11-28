"""FastAPI application factory.

``create_app`` builds a fresh app per call (no module-level app object). Only ``GET /healthz``
exists for now; run endpoints arrive with the service task (T17).
"""

from fastapi import FastAPI

from bast_agent.entrypoints.settings import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the REST application.

    Args:
        settings: Configuration (loaded from the environment when omitted).

    Returns:
        The configured ``FastAPI`` application.
    """
    app = FastAPI(title="bast-agent", version="0.1.0")
    app.state.settings = settings or Settings()

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        """Report liveness (no dependencies are checked)."""
        return {"status": "ok"}

    return app

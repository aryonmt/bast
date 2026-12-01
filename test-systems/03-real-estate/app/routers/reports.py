"""Owner reporting endpoints."""

from fastapi import APIRouter

from app.deps import CurrentUser, DbConnection

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])


@router.get("/owners")
def owner_report(
    user: CurrentUser,
    db: DbConnection,
) -> list[dict[str, object]]:
    """Return a synthetic owner contact report to authenticated users."""
    del user
    rows = db.execute(
        "SELECT username, display_name, phone, national_id FROM users"
        " WHERE role = 'owner' ORDER BY username"
    ).fetchall()
    return [dict(row) for row in rows]

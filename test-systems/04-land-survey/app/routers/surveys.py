"""Survey submission and review endpoints."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.deps import CurrentUser, DbConnection

router = APIRouter(prefix="/api/v1", tags=["surveys"])


class SurveyCreate(BaseModel):
    """Field measurement payload."""

    measured_area: int = Field(gt=0)
    notes: str = Field(min_length=3, max_length=300)


@router.get("/surveys")
def list_surveys(
    user: CurrentUser,
    db: DbConnection,
) -> list[dict[str, object]]:
    """List surveys for the signed-in surveyor or reviewer."""
    if user["role"] == "reviewer":
        rows = db.execute("SELECT * FROM surveys ORDER BY id").fetchall()
    elif user["role"] == "surveyor":
        rows = db.execute(
            "SELECT * FROM surveys WHERE surveyor_id = ? ORDER BY id",
            (user["username"],),
        ).fetchall()
    else:
        raise HTTPException(status_code=403, detail="survey_staff_required")
    return [dict(row) for row in rows]


@router.get("/surveys/{survey_id}")
def get_survey(
    survey_id: int,
    user: CurrentUser,
    db: DbConnection,
) -> dict[str, object]:
    """Return a survey record to a surveyor or reviewer."""
    if user["role"] not in {"surveyor", "reviewer"}:
        raise HTTPException(status_code=403, detail="survey_staff_required")
    row = db.execute("SELECT * FROM surveys WHERE id = ?", (survey_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="survey_not_found")
    return dict(row)


@router.post("/parcels/{parcel_id}/surveys", status_code=201)
def create_survey(
    parcel_id: int,
    payload: SurveyCreate,
    user: CurrentUser,
    db: DbConnection,
) -> dict[str, object]:
    """Create a draft survey for an existing parcel."""
    if user["role"] != "surveyor":
        raise HTTPException(status_code=403, detail="surveyor_required")
    parcel = db.execute(
        "SELECT parcel_id FROM parcels WHERE parcel_id = ?", (parcel_id,)
    ).fetchone()
    if parcel is None:
        raise HTTPException(status_code=404, detail="parcel_not_found")
    cursor = db.execute(
        "INSERT INTO surveys (parcel_id, surveyor_id, measured_area, notes, status)"
        " VALUES (?, ?, ?, ?, 'draft')",
        (parcel_id, user["username"], payload.measured_area, payload.notes),
    )
    return {"id": cursor.lastrowid, "status": "draft"}


@router.post("/surveys/{survey_id}/submit")
def submit_survey(
    survey_id: int,
    user: CurrentUser,
    db: DbConnection,
) -> dict[str, object]:
    """Submit the current surveyor's draft for review."""
    if user["role"] != "surveyor":
        raise HTTPException(status_code=403, detail="surveyor_required")
    cursor = db.execute(
        "UPDATE surveys SET status = 'submitted'"
        " WHERE id = ? AND surveyor_id = ? AND status = 'draft'",
        (survey_id, user["username"]),
    )
    if not cursor.rowcount:
        raise HTTPException(status_code=403, detail="own_draft_required")
    return {"id": survey_id, "status": "submitted"}


@router.post("/surveys/{survey_id}/approve")
def approve_survey(
    survey_id: int,
    user: CurrentUser,
    db: DbConnection,
) -> dict[str, object]:
    """Approve a submitted field survey."""
    if user["role"] not in {"reviewer", "surveyor"}:
        raise HTTPException(status_code=403, detail="reviewer_required")
    cursor = db.execute(
        "UPDATE surveys SET status = 'approved' WHERE id = ? AND status = 'submitted'",
        (survey_id,),
    )
    if not cursor.rowcount:
        raise HTTPException(status_code=409, detail="survey_not_submitted")
    return {"id": survey_id, "status": "approved"}

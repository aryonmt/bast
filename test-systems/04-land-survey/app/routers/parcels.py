"""Public parcel map and restricted owner details."""

import json

from fastapi import APIRouter, HTTPException

from app.deps import CurrentUser, DbConnection

router = APIRouter(prefix="/api/v1/parcels", tags=["parcels"])


@router.get("")
def list_parcels(db: DbConnection) -> list[dict[str, object]]:
    """Return public parcel outlines without owner identity."""
    rows = db.execute("SELECT parcel_id, area, boundary FROM parcels ORDER BY parcel_id").fetchall()
    return [
        {
            "parcel_id": row["parcel_id"],
            "area": row["area"],
            "boundary": json.loads(row["boundary"]),
        }
        for row in rows
    ]


@router.get("/{parcel_id}/owner")
def get_parcel_owner(
    parcel_id: int,
    user: CurrentUser,
    db: DbConnection,
) -> dict[str, str]:
    """Return owner contact details to an authenticated survey identity."""
    if user["role"] != "surveyor":
        raise HTTPException(status_code=403, detail="surveyor_required")
    row = db.execute(
        "SELECT u.display_name, u.phone, u.national_id FROM parcels p"
        " JOIN users u ON u.username = p.owner_id WHERE p.parcel_id = ?",
        (parcel_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="parcel_not_found")
    return dict(row)

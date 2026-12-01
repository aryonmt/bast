"""Property, moderation, offer-creation, and document endpoints."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.deps import CurrentUser, DbConnection

router = APIRouter(prefix="/api/v1", tags=["properties"])


class PropertyCreate(BaseModel):
    """Fields supplied by a property owner."""

    title: str = Field(min_length=3, max_length=100)
    address: str = Field(min_length=3, max_length=100)
    price: int = Field(gt=0)


class ModerationDecision(BaseModel):
    """Reviewer decision for a submitted listing."""

    decision: str


class OfferCreate(BaseModel):
    """Buyer offer amount."""

    amount: int = Field(gt=0)


@router.get("/properties")
def list_properties(db: DbConnection) -> list[dict[str, object]]:
    """List properties available to the public."""
    rows = db.execute(
        "SELECT id, title, address, price, status FROM properties"
        " WHERE status = 'published' ORDER BY id"
    ).fetchall()
    return [dict(row) for row in rows]


@router.get("/properties/{property_id}")
def get_property(property_id: int, db: DbConnection) -> dict[str, object]:
    """Return a published property summary."""
    row = db.execute(
        "SELECT id, title, address, price, status FROM properties"
        " WHERE id = ? AND status = 'published'",
        (property_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="property_not_found")
    return dict(row)


@router.post("/properties", status_code=201)
def create_property(
    payload: PropertyCreate,
    user: CurrentUser,
    db: DbConnection,
) -> dict[str, object]:
    """Create a listing that awaits reviewer moderation."""
    if user["role"] != "owner":
        raise HTTPException(status_code=403, detail="owner_required")
    cursor = db.execute(
        "INSERT INTO properties (owner_id, title, address, price, status)"
        " VALUES (?, ?, ?, ?, 'pending_review')",
        (user["username"], payload.title, payload.address, payload.price),
    )
    return {"id": cursor.lastrowid, "status": "pending_review"}


@router.post("/properties/{property_id}/moderate")
def moderate_property(
    property_id: int,
    payload: ModerationDecision,
    user: CurrentUser,
    db: DbConnection,
) -> dict[str, object]:
    """Publish or reject a pending listing as a reviewer."""
    if user["role"] != "reviewer":
        raise HTTPException(status_code=403, detail="reviewer_required")
    if payload.decision not in {"publish", "reject"}:
        raise HTTPException(status_code=422, detail="invalid_decision")
    cursor = db.execute(
        "UPDATE properties SET status = ? WHERE id = ? AND status = 'pending_review'",
        ("published" if payload.decision == "publish" else "rejected", property_id),
    )
    if not cursor.rowcount:
        raise HTTPException(status_code=409, detail="listing_not_pending")
    return {
        "id": property_id,
        "status": "published" if payload.decision == "publish" else "rejected",
    }


@router.post("/properties/{property_id}/publish")
def publish_property(
    property_id: int,
    user: CurrentUser,
    db: DbConnection,
) -> dict[str, object]:
    """Publish a listing through the intentionally weak agent route."""
    if user["role"] != "agent":
        raise HTTPException(status_code=403, detail="agent_required")
    cursor = db.execute(
        "UPDATE properties SET status = 'published' WHERE id = ?",
        (property_id,),
    )
    if not cursor.rowcount:
        raise HTTPException(status_code=404, detail="property_not_found")
    return {"id": property_id, "status": "published"}


@router.get("/properties/{property_id}/documents")
def list_documents(
    property_id: int,
    user: CurrentUser,
    db: DbConnection,
) -> list[dict[str, object]]:
    """Return confidential property files to owners or reviewers."""
    if user["role"] not in {"owner", "reviewer"}:
        raise HTTPException(status_code=403, detail="property_staff_required")
    rows = db.execute(
        "SELECT title, classification, body FROM documents WHERE property_id = ?",
        (property_id,),
    ).fetchall()
    if not rows:
        raise HTTPException(status_code=404, detail="documents_not_found")
    return [dict(row) for row in rows]


@router.post("/properties/{property_id}/offers", status_code=201)
def create_offer(
    property_id: int,
    payload: OfferCreate,
    user: CurrentUser,
    db: DbConnection,
) -> dict[str, object]:
    """Submit an offer for a published property."""
    if user["role"] != "buyer":
        raise HTTPException(status_code=403, detail="buyer_required")
    property_row = db.execute(
        "SELECT id FROM properties WHERE id = ? AND status = 'published'",
        (property_id,),
    ).fetchone()
    if property_row is None:
        raise HTTPException(status_code=409, detail="property_not_available")
    cursor = db.execute(
        "INSERT INTO offers (property_id, buyer_id, amount) VALUES (?, ?, ?)",
        (property_id, user["username"], payload.amount),
    )
    return {"id": cursor.lastrowid, "status": "submitted"}

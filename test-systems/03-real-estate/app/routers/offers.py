"""Offer and lease endpoints."""

from fastapi import APIRouter, HTTPException

from app.deps import CurrentUser, DbConnection

router = APIRouter(prefix="/api/v1", tags=["offers and leases"])


@router.get("/offers")
def list_offers(
    user: CurrentUser,
    db: DbConnection,
) -> list[dict[str, object]]:
    """List a buyer's offers or an owner's listing offers."""
    if user["role"] == "buyer":
        rows = db.execute(
            "SELECT id, property_id, buyer_id, amount, status FROM offers"
            " WHERE buyer_id = ? ORDER BY id",
            (user["username"],),
        ).fetchall()
    elif user["role"] == "owner":
        rows = db.execute(
            "SELECT o.id, o.property_id, o.buyer_id, o.amount, o.status"
            " FROM offers o JOIN properties p ON p.id = o.property_id"
            " WHERE p.owner_id = ? ORDER BY o.id",
            (user["username"],),
        ).fetchall()
    else:
        raise HTTPException(status_code=403, detail="buyer_or_owner_required")
    return [dict(row) for row in rows]


@router.get("/offers/{offer_id}")
def get_offer(
    offer_id: int,
    user: CurrentUser,
    db: DbConnection,
) -> dict[str, object]:
    """Return offer details to a buyer identity."""
    if user["role"] != "buyer":
        raise HTTPException(status_code=403, detail="buyer_required")
    row = db.execute(
        "SELECT id, property_id, buyer_id, amount, status FROM offers WHERE id = ?",
        (offer_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="offer_not_found")
    return dict(row)


@router.post("/offers/{offer_id}/accept")
def accept_offer(
    offer_id: int,
    user: CurrentUser,
    db: DbConnection,
) -> dict[str, object]:
    """Accept an offer and create a lease for its tenant."""
    if user["role"] != "owner":
        raise HTTPException(status_code=403, detail="owner_required")
    offer = db.execute(
        "SELECT o.id, o.property_id, o.buyer_id, o.amount, p.owner_id, p.status"
        " FROM offers o JOIN properties p ON p.id = o.property_id WHERE o.id = ?",
        (offer_id,),
    ).fetchone()
    if offer is None:
        raise HTTPException(status_code=404, detail="offer_not_found")
    if offer["owner_id"] != user["username"]:
        raise HTTPException(status_code=403, detail="listing_owner_required")
    db.execute("UPDATE offers SET status = 'accepted' WHERE id = ?", (offer_id,))
    cursor = db.execute(
        "INSERT INTO leases (offer_id, property_id, tenant_id, deposit, status)"
        " VALUES (?, ?, ?, ?, 'active')",
        (offer_id, offer["property_id"], offer["buyer_id"], offer["amount"] // 10),
    )
    return {"id": cursor.lastrowid, "offer_id": offer_id, "status": "accepted"}


@router.get("/leases")
def list_leases(
    user: CurrentUser,
    db: DbConnection,
) -> list[dict[str, object]]:
    """List leases visible to the tenant or listing owner."""
    if user["role"] == "buyer":
        rows = db.execute(
            "SELECT id, offer_id, property_id, tenant_id, deposit, status FROM leases"
            " WHERE tenant_id = ? ORDER BY id",
            (user["username"],),
        ).fetchall()
    elif user["role"] == "owner":
        rows = db.execute(
            "SELECT l.id, l.offer_id, l.property_id, l.tenant_id, l.deposit, l.status"
            " FROM leases l JOIN properties p ON p.id = l.property_id"
            " WHERE p.owner_id = ? ORDER BY l.id",
            (user["username"],),
        ).fetchall()
    else:
        raise HTTPException(status_code=403, detail="buyer_or_owner_required")
    return [dict(row) for row in rows]

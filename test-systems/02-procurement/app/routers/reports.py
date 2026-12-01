from __future__ import annotations

import csv
import io
import sqlite3
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Response

from ..deps import Conn, PageDep, allow, envelope, mask_iban, mask_tax_id
from ..rules import DEFAULT_FISCAL_YEAR, Role

router = APIRouter(tags=["reports"])

PAYMENT_COLUMNS = (
    "payment_number",
    "invoice_number",
    "vendor_code",
    "vendor_national_tax_id",
    "vendor_iban",
    "amount",
    "status",
    "executed_at",
)


def default_fiscal_year(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT value FROM app_config WHERE key = 'default_fiscal_year'").fetchone()
    try:
        return int(row["value"]) if row else DEFAULT_FISCAL_YEAR
    except ValueError:
        return DEFAULT_FISCAL_YEAR


def hours_between(start: str | None, end: str | None) -> float | None:
    if not start or not end:
        return None
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() / 3600


def average(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


@router.get(
    "/api/v1/reports/spend-by-department",
    operation_id="report_spend_by_department",
    summary="گزارش هزینه به تفکیک واحد",
    description="جمع پرداخت‌های اجراشده را برای هر واحد در یک سال مالی برمی‌گرداند. پیش‌فرض سال مالی جاری سامانه است.",
)
def report_spend_by_department(
    actor: Annotated[sqlite3.Row, allow(Role.FINANCE_MANAGER, Role.PROCUREMENT_MANAGER, Role.AUDITOR)],
    conn: Conn,
    fiscal_year: Annotated[int | None, Query(ge=1300, le=1500)] = None,
) -> dict[str, Any]:
    year = fiscal_year if fiscal_year is not None else default_fiscal_year(conn)
    rows = conn.execute(
        "SELECT d.id, d.code, d.name, COUNT(p.id) AS payment_count, COALESCE(SUM(p.amount), 0) AS total_paid "
        "FROM departments d "
        "LEFT JOIN purchase_orders po ON po.department_id = d.id AND po.fiscal_year = ? "
        "LEFT JOIN invoices i ON i.po_id = po.id "
        "LEFT JOIN payments p ON p.invoice_id = i.id AND p.status = 'executed' "
        "GROUP BY d.id ORDER BY d.id",
        (year,),
    ).fetchall()
    items = [
        {
            "department_code": row["code"],
            "department_name": row["name"],
            "payment_count": row["payment_count"],
            "total_paid": row["total_paid"],
        }
        for row in rows
    ]
    return {"fiscal_year": year, "items": items, "grand_total": sum(item["total_paid"] for item in items)}


@router.get(
    "/api/v1/reports/open-purchase-orders",
    operation_id="report_open_purchase_orders",
    summary="گزارش سفارش‌های باز",
    description="سفارش‌های صادرشده و دریافت‌جزئی را با مقدار و مبلغ مانده‌ی دریافت‌نشده برمی‌گرداند. سفارش‌های تک‌منبعی علامت single_source دارند.",
)
def report_open_purchase_orders(
    actor: Annotated[
        sqlite3.Row,
        allow(Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER, Role.WAREHOUSE, Role.AUDITOR),
    ],
    conn: Conn,
    page: PageDep,
) -> dict[str, Any]:
    status_filter = "po.status IN ('issued', 'partially_received')"
    total = conn.execute(f"SELECT COUNT(*) FROM purchase_orders po WHERE {status_filter}").fetchone()[0]
    rows = conn.execute(
        "SELECT po.id, po.number, po.status, po.total_amount, po.issued_at, po.single_source, "
        "v.code AS vendor_code, v.name AS vendor_name, d.code AS department_code, "
        "COALESCE(SUM(l.quantity), 0) AS ordered_qty, COALESCE(SUM(l.received_qty), 0) AS received_qty, "
        "COALESCE(SUM(l.received_qty * l.unit_price), 0) AS received_value "
        "FROM purchase_orders po "
        "JOIN vendors v ON v.id = po.vendor_id "
        "JOIN departments d ON d.id = po.department_id "
        "LEFT JOIN po_lines l ON l.po_id = po.id "
        f"WHERE {status_filter} GROUP BY po.id ORDER BY po.issued_at, po.id LIMIT ? OFFSET ?",
        (page.limit, page.offset),
    ).fetchall()
    items = [
        {
            "id": row["id"],
            "number": row["number"],
            "status": row["status"],
            "vendor_code": row["vendor_code"],
            "vendor_name": row["vendor_name"],
            "department_code": row["department_code"],
            "total_amount": row["total_amount"],
            "ordered_qty": row["ordered_qty"],
            "received_qty": row["received_qty"],
            "open_qty": row["ordered_qty"] - row["received_qty"],
            "received_amount": row["received_value"],
            "open_amount": row["total_amount"] - row["received_value"],
            "single_source": bool(row["single_source"]),
            "issued_at": row["issued_at"],
        }
        for row in rows
    ]
    return envelope(items, total, page)


@router.get(
    "/api/v1/reports/vendor-performance",
    operation_id="report_vendor_performance",
    summary="گزارش عملکرد تأمین‌کنندگان",
    description="برای هر تأمین‌کننده تعداد و جمع مبلغ سفارش‌ها و میانگین امتیاز ارزیابی را برمی‌گرداند. سفارش‌های لغوشده و ردشده در جمع حساب نمی‌شوند.",
)
def report_vendor_performance(
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER, Role.AUDITOR)],
    conn: Conn,
) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT v.id, v.code, v.name, v.status, "
        "(SELECT COUNT(*) FROM purchase_orders po WHERE po.vendor_id = v.id "
        " AND po.status NOT IN ('cancelled', 'rejected')) AS po_count, "
        "(SELECT COALESCE(SUM(po.total_amount), 0) FROM purchase_orders po WHERE po.vendor_id = v.id "
        " AND po.status NOT IN ('cancelled', 'rejected')) AS po_total, "
        "(SELECT COUNT(*) FROM purchase_orders po WHERE po.vendor_id = v.id AND po.single_source = 1 "
        " AND po.status NOT IN ('cancelled', 'rejected')) AS single_source_count, "
        "(SELECT AVG(e.score) FROM vendor_evaluations e WHERE e.vendor_id = v.id) AS avg_score, "
        "(SELECT COUNT(*) FROM vendor_evaluations e WHERE e.vendor_id = v.id) AS evaluation_count "
        "FROM vendors v ORDER BY v.id"
    ).fetchall()
    items = [
        {
            "vendor_id": row["id"],
            "vendor_code": row["code"],
            "vendor_name": row["name"],
            "status": row["status"],
            "po_count": row["po_count"],
            "po_total_amount": row["po_total"],
            "single_source_po_count": row["single_source_count"],
            "avg_score": round(row["avg_score"], 2) if row["avg_score"] is not None else None,
            "evaluation_count": row["evaluation_count"],
        }
        for row in rows
    ]
    return {"items": items, "total": len(items)}


@router.get(
    "/api/v1/reports/payments",
    operation_id="report_payments",
    summary="گزارش پرداخت‌ها",
    description="همه‌ی پرداخت‌ها را با شماره‌ی فاکتور و مشخصات تأمین‌کننده در قالب JSON یا CSV برمی‌گرداند. شبا و شناسه‌ی ملی تأمین‌کننده در هر دو قالب ماسک می‌شوند.",
    responses={200: {"content": {"application/json": {}, "text/csv": {}}}},
)
def report_payments(
    actor: Annotated[sqlite3.Row, allow(Role.FINANCE_MANAGER, Role.ACCOUNTS_PAYABLE, Role.AUDITOR)],
    conn: Conn,
    format: Annotated[Literal["json", "csv"], Query()] = "json",
) -> Any:
    rows = conn.execute(
        "SELECT p.number AS payment_number, i.number AS invoice_number, v.code AS vendor_code, "
        "v.national_tax_id, v.iban, p.amount, p.status, p.executed_at "
        "FROM payments p JOIN invoices i ON i.id = p.invoice_id JOIN vendors v ON v.id = i.vendor_id "
        "ORDER BY p.id"
    ).fetchall()
    items = [
        {
            "payment_number": row["payment_number"],
            "invoice_number": row["invoice_number"],
            "vendor_code": row["vendor_code"],
            "vendor_national_tax_id": mask_tax_id(row["national_tax_id"]),
            "vendor_iban": mask_iban(row["iban"]),
            "amount": row["amount"],
            "status": row["status"],
            "executed_at": row["executed_at"],
        }
        for row in rows
    ]
    if format == "csv":
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=PAYMENT_COLUMNS)
        writer.writeheader()
        for item in items:
            writer.writerow({key: "" if item[key] is None else item[key] for key in PAYMENT_COLUMNS})
        return Response(
            content=buffer.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="payments.csv"'},
        )
    return {"items": items, "total": len(items)}


@router.get(
    "/api/v1/reports/budget-utilization",
    operation_id="report_budget_utilization",
    summary="گزارش مصرف بودجه",
    description="برای هر بودجه درصد مصرف (تعهد به‌علاوه‌ی هزینه نسبت به تخصیص) و مانده را برمی‌گرداند. فیلتر سال مالی اختیاری است.",
)
def report_budget_utilization(
    actor: Annotated[sqlite3.Row, allow(Role.FINANCE_MANAGER, Role.AUDITOR)],
    conn: Conn,
    fiscal_year: Annotated[int | None, Query(ge=1300, le=1500)] = None,
) -> dict[str, Any]:
    sql = (
        "SELECT b.*, d.code AS department_code, d.name AS department_name "
        "FROM budgets b JOIN departments d ON d.id = b.department_id"
    )
    params: tuple[Any, ...] = ()
    if fiscal_year is not None:
        sql += " WHERE b.fiscal_year = ?"
        params = (fiscal_year,)
    rows = conn.execute(f"{sql} ORDER BY b.fiscal_year DESC, b.id", params).fetchall()
    items = []
    for row in rows:
        used = row["committed"] + row["spent"]
        allocated = row["allocated"]
        items.append(
            {
                "budget_id": row["id"],
                "department_code": row["department_code"],
                "department_name": row["department_name"],
                "fiscal_year": row["fiscal_year"],
                "allocated": allocated,
                "committed": row["committed"],
                "spent": row["spent"],
                "remaining": allocated - used,
                "utilization_pct": round(used / allocated * 100, 2) if allocated else 0.0,
                "spent_pct": round(row["spent"] / allocated * 100, 2) if allocated else 0.0,
            }
        )
    return {"items": items, "total": len(items)}


@router.get(
    "/api/v1/reports/cycle-times",
    operation_id="report_cycle_times",
    summary="گزارش زمان چرخه",
    description="میانگین ساعت از ارسال درخواست تا تصمیم واحد و از تصمیم واحد تا ایجاد سفارش خرید را برمی‌گرداند.",
)
def report_cycle_times(
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_MANAGER, Role.AUDITOR)],
    conn: Conn,
) -> dict[str, Any]:
    decisions = conn.execute(
        "SELECT submitted_at, decided_at FROM requisitions "
        "WHERE submitted_at IS NOT NULL AND decided_at IS NOT NULL"
    ).fetchall()
    to_decision = [
        value for value in (hours_between(row["submitted_at"], row["decided_at"]) for row in decisions) if value is not None
    ]
    orders = conn.execute(
        "SELECT r.decided_at, MIN(po.created_at) AS po_created_at FROM requisitions r "
        "JOIN purchase_orders po ON po.requisition_id = r.id "
        "WHERE r.decided_at IS NOT NULL GROUP BY r.id"
    ).fetchall()
    to_order = [
        value for value in (hours_between(row["decided_at"], row["po_created_at"]) for row in orders) if value is not None
    ]
    return {
        "submit_to_decision_avg_hours": average(to_decision),
        "submit_to_decision_count": len(to_decision),
        "decision_to_po_avg_hours": average(to_order),
        "decision_to_po_count": len(to_order),
    }

"""Business thresholds, role names and validation constants.

Values follow the business rules in benchmark/BUILD_SPEC.md (section 3).
"""

from __future__ import annotations

DEPT_APPROVAL_LIMIT = 500_000_000
PO_FINANCE_CO_APPROVAL_ABOVE = 500_000_000
PAYMENT_FINANCE_APPROVAL_ABOVE = 300_000_000
MIN_BIDS = 3
INVOICE_TOLERANCE_PCT = 2.0
ATTACHMENT_MAX_BYTES = 5 * 1024 * 1024
ATTACHMENT_MIME_TYPES = {
    "application/pdf": "pdf",
    "image/png": "png",
    "image/jpeg": "jpg",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
}
CLASSIFICATIONS = ("public", "internal", "confidential")
PASSWORD_MIN_LENGTH = 10
TOKEN_TTL_SECONDS = 8 * 3600
DELEGATION_MAX_DAYS = 30
SINGLE_SOURCE_MIN_REASON = 20
REJECT_MIN_REASON = 5
FORCE_CLOSE_MIN_REASON = 10
PAGE_DEFAULT = 50
PAGE_MAX = 200
DEFAULT_FISCAL_YEAR = 1405
NATIONAL_ID_PATTERN = r"^\d{10}$"
TAX_ID_PATTERN = r"^\d{11}$"
IBAN_PATTERN = r"^IR\d{24}$"


class Role:
    REQUESTER = "requester"
    DEPT_MANAGER = "department_manager"
    PROCUREMENT_OFFICER = "procurement_officer"
    PROCUREMENT_MANAGER = "procurement_manager"
    WAREHOUSE = "warehouse_keeper"
    ACCOUNTS_PAYABLE = "accounts_payable"
    FINANCE_MANAGER = "finance_manager"
    VENDOR = "vendor"
    AUDITOR = "auditor"
    SYSTEM_ADMIN = "system_admin"


ALL_ROLES = (
    Role.REQUESTER,
    Role.DEPT_MANAGER,
    Role.PROCUREMENT_OFFICER,
    Role.PROCUREMENT_MANAGER,
    Role.WAREHOUSE,
    Role.ACCOUNTS_PAYABLE,
    Role.FINANCE_MANAGER,
    Role.VENDOR,
    Role.AUDITOR,
    Role.SYSTEM_ADMIN,
)
PROCUREMENT_ROLES = (Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER)
PROCUREMENT_VIEW_ROLES = (Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER, Role.AUDITOR)
BUSINESS_VIEW_ROLES = (
    Role.PROCUREMENT_OFFICER,
    Role.PROCUREMENT_MANAGER,
    Role.WAREHOUSE,
    Role.ACCOUNTS_PAYABLE,
    Role.FINANCE_MANAGER,
    Role.AUDITOR,
)

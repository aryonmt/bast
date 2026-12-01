"""Pydantic schemas (request and response models) with Persian descriptions."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Role = Literal[
    "customer", "credit_officer", "collateral_appraiser", "branch_manager",
    "regional_manager", "treasury_clerk", "auditor", "admin",
]
ProductCode = Literal["PERSONAL", "BUSINESS", "MORTGAGE"]


class ErrorBody(BaseModel):
    detail: str = Field(description="پیام خطا")
    code: str | None = Field(default=None, description="کد ماشینی خطا، مثلاً WORKFLOW_STATE")


class LoginRequest(BaseModel):
    username: str = Field(examples=["customer_ali"])
    password: str = Field(examples=["********"])


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(description="مدت اعتبار توکن به ثانیه")
    role: Role


class UserOut(BaseModel):
    id: int
    username: str
    role: Role
    full_name: str
    phone: str
    branch_id: int
    national_id: str = Field(description="کد ملی؛ برای نقش‌های غیرمدیریتی به‌صورت ماسک‌شده")


class ProfileUpdate(BaseModel):
    """به‌روزرسانی اطلاعات تماس کاربر جاری."""

    model_config = ConfigDict(extra="allow")
    full_name: str | None = Field(default=None, max_length=80)
    phone: str | None = Field(default=None, pattern=r"^09\d{9}$", examples=["09121234567"])


class ProductOut(BaseModel):
    code: ProductCode
    title: str
    annual_rate: float = Field(description="نرخ سود سالانه (کسر اعشاری)")
    min_term_months: int
    max_term_months: int
    min_amount: int = Field(description="حداقل مبلغ به تومان")


class CreditSummary(BaseModel):
    rating: Literal["A", "B", "C", "D"]
    ceiling: int = Field(description="سقف اعتبار مجاز برای کل تسهیلات فعال (تومان)")
    committed_exposure: int = Field(description="مجموع تعهد فعلی (پرونده‌های در جریان و مانده وام‌های فعال)")
    available: int


class CreditReport(BaseModel):
    customer_id: int
    customer_name: str
    national_id: str
    rating: str
    score: int
    monthly_income: int
    bounced_cheques: int
    report_notes: str


class ApplicationCreate(BaseModel):
    product_code: ProductCode
    amount: int = Field(gt=0, description="مبلغ درخواستی به تومان", examples=[150_000_000])
    term_months: int = Field(gt=0, description="مدت بازپرداخت به ماه", examples=[24])
    purpose: str = Field(default="", max_length=200)
    iban: str = Field(pattern=r"^IR\d{24}$", description="شبا حساب مقصد واریز", examples=["IR120170000000012345678901"])
    customer_id: int | None = Field(
        default=None, description="فقط برای ثبت به نیابت از مشتری توسط کارشناس یا مدیر شعبه؛ مشتری آن را نمی‌فرستد"
    )


class ApplicationUpdate(BaseModel):
    amount: int | None = Field(default=None, gt=0)
    term_months: int | None = Field(default=None, gt=0)
    purpose: str | None = Field(default=None, max_length=200)
    iban: str | None = Field(default=None, pattern=r"^IR\d{24}$")


class ApplicationSummary(BaseModel):
    id: int
    application_no: str
    customer_id: int
    product_code: ProductCode
    amount: int
    term_months: int
    status: str
    branch_id: int
    created_at: str


class ApplicationDetail(ApplicationSummary):
    purpose: str
    iban: str
    interest_rate: float
    created_by: int
    credit_reviewer_id: int | None
    approver_id: int | None
    risk_score: int | None = Field(description="امتیاز ریسک محاسبه‌شده در بررسی اعتباری")
    internal_notes: str = Field(description="یادداشت‌های بررسی")
    rejection_reason: str
    total_payable: int
    outstanding_balance: int
    settlement_discount: int
    approved_at: str | None
    contract_signed_at: str | None
    disbursed_at: str | None
    updated_at: str


class ApplicationPage(BaseModel):
    items: list[ApplicationSummary]
    total: int
    page: int
    page_size: int


class CreditReviewRequest(BaseModel):
    decision: Literal["pass", "reject"]
    notes: str = Field(default="", max_length=500)


class ApproveRequest(BaseModel):
    comment: str = Field(default="", max_length=300)


class RejectRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class SignContractRequest(BaseModel):
    accept_terms: bool = Field(description="باید true باشد")


class ContractOut(BaseModel):
    application_id: int
    application_no: str
    customer_name: str
    customer_national_id: str
    product_code: str
    amount: int
    term_months: int
    interest_rate: float
    total_payable: int
    iban: str
    status: str
    signed_at: str | None
    text: str


class GuarantorCreate(BaseModel):
    national_id: str = Field(pattern=r"^\d{10}$", examples=["0099887766"])
    full_name: str = Field(min_length=2, max_length=80)
    phone: str = Field(default="", pattern=r"^(09\d{9})?$")


class GuarantorUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=80)
    phone: str | None = Field(default=None, pattern=r"^(09\d{9})?$")


class GuarantorOut(BaseModel):
    id: int
    application_id: int
    national_id: str
    full_name: str
    phone: str


class CollateralCreate(BaseModel):
    kind: Literal["real_estate", "vehicle", "deposit", "other"]
    estimated_value: int = Field(gt=0)
    description: str = Field(default="", max_length=200)


class CollateralDecision(BaseModel):
    decision: Literal["approve", "reject"]
    note: str = Field(default="", max_length=300)


class CollateralOut(BaseModel):
    id: int
    application_id: int
    kind: str
    estimated_value: int
    description: str
    status: Literal["pending", "approved", "rejected"]
    decision_note: str


class DisbursementResult(BaseModel):
    application_id: int
    status: str
    amount: int
    installments: int


class BatchDisburseRequest(BaseModel):
    application_ids: list[int] = Field(min_length=1, max_length=20)


class BatchItemResult(BaseModel):
    application_id: int
    ok: bool
    status: str | None = None
    error: str | None = None


class InstallmentOut(BaseModel):
    id: int
    application_id: int
    seq: int
    due_date: str
    amount: int
    paid_amount: int
    status: Literal["due", "paid"]


class PayInstallmentRequest(BaseModel):
    amount: int = Field(gt=0, description="باید دقیقاً برابر مبلغ قسط باشد")


class PaymentResult(BaseModel):
    installment: InstallmentOut
    outstanding_balance: int
    loan_status: str


class SettlementQuote(BaseModel):
    application_id: int
    discount_applied: int
    total_discount: int
    outstanding_balance: int


class SettleRequest(BaseModel):
    amount: int = Field(gt=0, description="باید برابر مانده تسویه باشد")


class LoanReportRow(BaseModel):
    application_no: str
    customer_name: str
    customer_national_id: str
    branch_id: int
    product_code: str
    amount: int
    status: str
    outstanding_balance: int


class LoanReport(BaseModel):
    rows: list[LoanReportRow]
    total: int


class AuditEntry(BaseModel):
    id: int
    ts: str
    actor_id: int | None
    action: str
    entity: str
    entity_id: int | None
    detail: str


class ResetResult(BaseModel):
    reset: bool
    users: int

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=1, max_length=255)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int | None = None


class PasswordResetRequestIn(BaseModel):
    email: EmailStr


class PasswordResetRequestOut(BaseModel):
    message: str
    dev_token: str | None = Field(default=None, description="Only returned outside production for testing.")


class PasswordResetConfirmIn(BaseModel):
    token: str = Field(min_length=16, max_length=200)
    new_password: str = Field(min_length=8, max_length=72)


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=72)


class SessionOut(ORM):
    id: str
    user_agent: str
    ip: str
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None


class KycIn(BaseModel):
    bvn: str = Field(pattern=r"^\d{11}$", description="11-digit Nigerian BVN")
    selfie_image: str = Field(
        min_length=64,
        max_length=8_000_000,
        description="Base64 selfie image. A data:image/...;base64, prefix is allowed.",
    )


class RecipientIn(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    kind: Literal["savings", "external"]
    bank_code: str | None = Field(default=None, pattern=r"^\d{3,6}$")
    account_number: str | None = Field(default=None, pattern=r"^\d{10}$")

    @model_validator(mode="after")
    def _check(self):
        if self.kind == "external" and not (self.bank_code and self.account_number):
            raise ValueError("external recipients need bank_code and account_number")
        return self


class RecipientOut(ORM):
    id: str
    label: str
    kind: str
    bank_code: str | None
    account_number: str | None
    account_name: str | None


class RecipientUpdateIn(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=100)
    bank_code: str | None = Field(default=None, pattern=r"^\d{3,6}$")
    account_number: str | None = Field(default=None, pattern=r"^\d{10}$")


class WalletIn(BaseModel):
    label: str = Field(min_length=1, max_length=100)


class WalletUpdateIn(BaseModel):
    label: str = Field(min_length=1, max_length=100)


class WalletOut(BaseModel):
    id: str
    label: str
    balance: int
    total_in: int


class RuleIn(BaseModel):
    recipient_id: str
    kind: Literal["percent", "fixed", "remainder"]
    value: int = Field(default=0, ge=0, description="percent: basis points (1000 = 10%). fixed: kobo. remainder: ignored.")
    priority: int = 0

    @model_validator(mode="after")
    def _check(self):
        if self.kind == "percent" and not 1 <= self.value <= 10_000:
            raise ValueError("percent value must be 1..10000 basis points")
        if self.kind == "fixed" and self.value <= 0:
            raise ValueError("fixed value must be positive kobo")
        return self


class RuleUpdateIn(BaseModel):
    recipient_id: str | None = None
    kind: Literal["percent", "fixed", "remainder"] | None = None
    value: int | None = Field(default=None, ge=0)
    priority: int | None = None


class RuleOut(ORM):
    id: str
    recipient_id: str
    kind: str
    value: int
    priority: int


class IncomeIn(BaseModel):
    amount: int = Field(gt=0, description="kobo")
    pay_day: int = Field(ge=1, le=31)
    start_date: date | None = None


class IncomeUpdateIn(BaseModel):
    amount: int | None = Field(default=None, gt=0)
    pay_day: int | None = Field(default=None, ge=1, le=31)


class IncomeOut(ORM):
    id: str
    amount: int
    pay_day: int
    next_run_date: date


class CollectionAccountOut(ORM):
    id: str
    provider: str
    account_number: str
    account_name: str
    bank_name: str
    active: bool


class PayInIn(BaseModel):
    amount: int = Field(gt=0, description="kobo; sandbox only")


class PayInOut(ORM):
    id: str
    provider_reference: str
    amount: int
    status: str
    run_id: str | None
    error: str | None
    created_at: datetime


class PayInResultOut(BaseModel):
    payin: PayInOut
    run: "RunOut | None" = None


class PreviewIn(BaseModel):
    amount: int = Field(gt=0, description="kobo")


class AllocationOut(BaseModel):
    rule_id: str
    recipient_id: str
    amount: int


class PreviewOut(BaseModel):
    allocations: list[AllocationOut]
    unallocated: int


class RunNowIn(BaseModel):
    income_id: str
    period: str | None = Field(default=None, pattern=r"^[0-9A-Za-z\-]{1,20}$", description="defaults to current YYYY-MM")


class RunItemOut(ORM):
    id: str
    rule_id: str
    recipient_id: str
    amount: int
    status: str
    attempts: int
    provider_reference: str | None
    error: str | None


class RunOut(ORM):
    id: str
    income_id: str
    period: str
    amount: int
    unallocated: int
    status: str
    trigger: str
    payin_id: str | None
    error: str | None
    created_at: datetime
    items: list[RunItemOut]


class LedgerEntryOut(ORM):
    id: str
    txn_id: str
    account: str
    direction: str
    amount: int
    memo: str
    created_at: datetime


class NotificationOut(ORM):
    id: str
    type: str
    title: str
    body: str
    read: bool
    created_at: datetime


class StatementOut(BaseModel):
    start_date: date | None
    end_date: date | None
    opening_balance: int
    closing_balance: int
    total_in: int
    total_out: int
    entries: list[LedgerEntryOut]


PayInResultOut.model_rebuild()

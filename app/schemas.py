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


class IncomeOut(ORM):
    id: str
    amount: int
    pay_day: int
    next_run_date: date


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

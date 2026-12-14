from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user, verified_user
from app.db.session import get_db
from app.engine.split import SplitError, compute_split
from app.models import Income, Recipient, Rule, User
from app.schemas import PreviewIn, PreviewOut, RuleIn, RuleOut, RuleUpdateIn
from app.services import audit, cycle_service
from app.services.cycle_service import rule_specs

router = APIRouter(prefix="/rules", tags=["rules"])


def _owned(db: Session, user: User, rule_id: str) -> Rule:
    rule = db.get(Rule, rule_id)
    if not rule or rule.user_id != user.id or not rule.active:
        raise HTTPException(404, "Rule not found")
    return rule


def _validate_against_incomes(db: Session, user: User) -> None:
    specs = rule_specs(db, user.id)
    for income in db.scalars(select(Income).where(Income.user_id == user.id, Income.active.is_(True))):
        result = compute_split(income.amount, specs)
        cycle_service.check_limits(result, income.amount)


@router.post("", response_model=RuleOut, status_code=201)
def create_rule(body: RuleIn, user: User = Depends(verified_user), db: Session = Depends(get_db)):
    rec = db.get(Recipient, body.recipient_id)
    if not rec or rec.user_id != user.id or not rec.active:
        raise HTTPException(404, "Recipient not found")
    rule = Rule(user_id=user.id, recipient_id=rec.id, kind=body.kind, value=body.value, priority=body.priority)
    db.add(rule)
    db.flush()
    # Validate the whole rule set against every active income before accepting it.
    try:
        _validate_against_incomes(db, user)
    except SplitError as e:
        db.rollback()
        raise HTTPException(422, str(e))
    audit.log_event(db, user.id, "rule.created", rule_id=rule.id)
    db.commit()
    return rule


@router.get("", response_model=list[RuleOut])
def list_rules(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Rule).where(Rule.user_id == user.id, Rule.active.is_(True)).order_by(Rule.priority)).all()


@router.get("/{rule_id}", response_model=RuleOut)
def get_rule(rule_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _owned(db, user, rule_id)


@router.patch("/{rule_id}", response_model=RuleOut)
def update_rule(rule_id: str, body: RuleUpdateIn, user: User = Depends(verified_user),
                db: Session = Depends(get_db)):
    rule = _owned(db, user, rule_id)
    if body.recipient_id is not None:
        rec = db.get(Recipient, body.recipient_id)
        if not rec or rec.user_id != user.id or not rec.active:
            raise HTTPException(404, "Recipient not found")
        rule.recipient_id = rec.id
    kind = body.kind or rule.kind
    value = rule.value if body.value is None else body.value
    if kind == "percent" and not 1 <= value <= 10_000:
        raise HTTPException(422, "percent value must be 1..10000 basis points")
    if kind == "fixed" and value <= 0:
        raise HTTPException(422, "fixed value must be positive kobo")
    rule.kind = kind
    rule.value = 0 if kind == "remainder" else value
    if body.priority is not None:
        rule.priority = body.priority
    db.flush()
    try:
        _validate_against_incomes(db, user)
    except SplitError as e:
        db.rollback()
        raise HTTPException(422, str(e))
    audit.log_event(db, user.id, "rule.updated", rule_id=rule.id)
    db.commit()
    return rule


@router.delete("/{rule_id}", status_code=204)
def delete_rule(rule_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rule = _owned(db, user, rule_id)
    rule.active = False
    audit.log_event(db, user.id, "rule.deleted", rule_id=rule.id)
    db.commit()


@router.post("/preview", response_model=PreviewOut)
def preview(body: PreviewIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Show how an amount would be split with the current rules, without moving money."""
    try:
        res = compute_split(body.amount, rule_specs(db, user.id))
        cycle_service.check_limits(res, body.amount)
    except SplitError as e:
        raise HTTPException(422, str(e))
    return PreviewOut(allocations=[a.__dict__ for a in res.allocations], unallocated=res.unallocated)

from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user, verified_user
from app.db.session import get_db
from app.models import Income, User
from app.schemas import IncomeIn, IncomeOut
from app.services.schedule import first_pay_date

router = APIRouter(prefix="/income", tags=["income"])


@router.post("", response_model=IncomeOut, status_code=201)
def create_income(body: IncomeIn, user: User = Depends(verified_user), db: Session = Depends(get_db)):
    inc = Income(user_id=user.id, amount=body.amount, pay_day=body.pay_day,
                 next_run_date=first_pay_date(body.pay_day, body.start_date or date.today()))
    db.add(inc)
    db.commit()
    return inc


@router.get("", response_model=list[IncomeOut])
def list_income(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Income).where(Income.user_id == user.id, Income.active.is_(True))).all()


@router.delete("/{income_id}", status_code=204)
def delete_income(income_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    inc = db.get(Income, income_id)
    if not inc or inc.user_id != user.id or not inc.active:
        raise HTTPException(404, "Income not found")
    inc.active = False
    db.commit()

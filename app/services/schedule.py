import calendar
from datetime import date


def _pay_date(year: int, month: int, pay_day: int) -> date:
    return date(year, month, min(pay_day, calendar.monthrange(year, month)[1]))


def first_pay_date(pay_day: int, today: date) -> date:
    d = _pay_date(today.year, today.month, pay_day)
    return d if d >= today else next_pay_date(pay_day, d)


def next_pay_date(pay_day: int, after: date) -> date:
    year, month = after.year + (after.month == 12), after.month % 12 + 1
    return _pay_date(year, month, pay_day)

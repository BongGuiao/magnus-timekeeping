"""Payslip payload assembly from persisted payroll results (no recalculation)."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from app.payroll.domain.entities.gross_payroll import GrossPayResult

PayslipStatus = Literal["CALCULATED", "APPROVED"]

CASH_BENEFIT_CATEGORIES = {"CASH_ALLOWANCE", "ONE_TIME_BONUS", "REIMBURSEMENT"}
NON_CASH_BENEFIT_CATEGORIES = {"EMPLOYER_PAID_INSURANCE", "NON_CASH"}
CONTRIBUTION_LABELS = {"SSS": "SSS", "PHILHEALTH": "PhilHealth", "PAGIBIG": "Pag-IBIG"}

TIME_FIELDS = (
    "scheduled_days",
    "paid_days",
    "required_work_minutes",
    "regular_minutes",
    "late_minutes",
    "undertime_minutes",
    "absence_minutes",
    "paid_leave_minutes",
    "unpaid_leave_minutes",
    "ordinary_ot_minutes",
    "rest_day_minutes",
    "rest_day_ot_minutes",
    "special_day_minutes",
    "special_day_ot_minutes",
    "holiday_minutes",
    "holiday_ot_minutes",
    "unworked_holiday_minutes",
    "night_regular_minutes",
    "night_ot_minutes",
    "incentive_waived_minutes",
)


class PayslipNotFoundError(LookupError):
    pass


class PayslipNotAvailableError(LookupError):
    """The payslip exists but is not visible to the requester yet."""


@dataclass(frozen=True)
class LoanBalance:
    reference_number: str
    outstanding_balance: Decimal


@dataclass(frozen=True)
class PayslipSource:
    company_name: str
    payroll_group_code: str
    payroll_group_name: str
    rate_type: str
    pay_frequency: str
    cutoff_id: UUID
    cutoff_code: str
    period_start: date
    period_end: date
    pay_date: date
    locked_at: datetime | None
    calculated_at: datetime
    employee_id: UUID
    employee_no: str
    employee_name: str
    position: str | None
    department: str | None
    tin_no: str | None
    sss_no: str | None
    philhealth_no: str | None
    pagibig_no: str | None
    time_result: dict[str, Decimal | int]
    result: GrossPayResult
    loan_balances: dict[UUID, LoanBalance] = field(default_factory=dict)


def mask_identifier(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    raw = value.strip()
    digits = [index for index, char in enumerate(raw) if char.isalnum()]
    keep = set(digits[-4:])
    return "".join(
        char if index in keep or not char.isalnum() else "*"
        for index, char in enumerate(raw)
    )


def payslip_status(locked_at: datetime | None) -> PayslipStatus:
    return "APPROVED" if locked_at is not None else "CALCULATED"


def ensure_visible(source: PayslipSource, *, self_service: bool) -> None:
    if source.result.net_amount is None:
        raise PayslipNotFoundError("Net payroll has not been calculated for this employee.")
    if self_service and source.locked_at is None:
        raise PayslipNotAvailableError("This payslip is available once payroll is approved.")


def _money(value: Decimal | None) -> Decimal:
    return (value or Decimal(0)).quantize(Decimal("0.01"))


def build_payslip(source: PayslipSource, *, self_service: bool = False) -> dict:
    ensure_visible(source, self_service=self_service)
    result = source.result
    status = payslip_status(source.locked_at)

    earnings = [
        {
            "code": line.component_code,
            "kind": "EARNING",
            "minutes": line.minutes,
            "multiplier": str(line.multiplier),
            "amount": _money(line.amount),
        }
        for line in result.lines
        if line.amount != 0 or line.component_code == "MONTHLY_BASE"
    ]
    deductions: list[dict] = []
    non_cash: list[dict] = []
    for benefit in result.benefit_lines:
        amount = _money(benefit.amount)
        if benefit.category in CASH_BENEFIT_CATEGORIES:
            earnings.append({
                "code": benefit.benefit_code,
                "label": benefit.benefit_name,
                "kind": "TAXABLE_BENEFIT" if benefit.tax_treatment == "TAXABLE" else "NON_TAXABLE_BENEFIT",
                "minutes": None,
                "multiplier": None,
                "amount": amount,
            })
        elif benefit.category == "EMPLOYEE_DEDUCTION":
            balance = source.loan_balances.get(benefit.loan_id) if benefit.loan_id else None
            deductions.append({
                "code": benefit.benefit_code,
                "label": benefit.benefit_name,
                "kind": "LOAN" if benefit.loan_id else "OTHER_DEDUCTION",
                "amount": amount,
                "loan_reference": balance.reference_number if balance else None,
                "remaining_balance": _money(balance.outstanding_balance) if balance else None,
            })
        elif benefit.category in NON_CASH_BENEFIT_CATEGORIES:
            non_cash.append({"code": benefit.benefit_code, "label": benefit.benefit_name, "amount": amount})

    contribution_deductions = [
        {
            "code": line.program_code,
            "label": f"{CONTRIBUTION_LABELS.get(line.program_code, line.program_code)} (EE)",
            "kind": "CONTRIBUTION",
            "amount": _money(line.employee_amount),
            "loan_reference": None,
            "remaining_balance": None,
        }
        for line in result.contribution_lines
    ]
    tax_deduction = {
        "code": "WITHHOLDING_TAX",
        "label": "Withholding tax",
        "kind": "TAX",
        "amount": _money(result.withholding_tax),
        "loan_reference": None,
        "remaining_balance": None,
    }
    all_deductions = [*contribution_deductions, tax_deduction, *deductions]

    gross_pay = _money(result.gross_amount)
    cash_benefits = _money(result.cash_benefit_amount)
    total_earnings = _money(gross_pay + cash_benefits)
    total_deductions = _money(sum((item["amount"] for item in all_deductions), Decimal(0)))
    net_pay = _money(result.net_amount)

    return {
        "status": status,
        "is_draft": status != "APPROVED",
        "company_name": source.company_name,
        "payroll_group": {
            "code": source.payroll_group_code,
            "name": source.payroll_group_name,
            "pay_frequency": source.pay_frequency,
        },
        "cutoff": {
            "id": source.cutoff_id,
            "code": source.cutoff_code,
            "period_start": source.period_start,
            "period_end": source.period_end,
            "pay_date": source.pay_date,
            "approved_at": source.locked_at,
            "calculated_at": source.calculated_at,
        },
        "employee": {
            "id": source.employee_id,
            "employee_no": source.employee_no,
            "full_name": source.employee_name,
            "position": source.position,
            "department": source.department,
            "tin_no": mask_identifier(source.tin_no),
            "sss_no": mask_identifier(source.sss_no),
            "philhealth_no": mask_identifier(source.philhealth_no),
            "pagibig_no": mask_identifier(source.pagibig_no),
            "rate_type": source.rate_type,
            "base_rate": _money(result.base_rate) if result.base_rate is not None else None,
            "currency": result.currency or "PHP",
        },
        "time_summary": {key: source.time_result.get(key, 0) for key in TIME_FIELDS},
        "earnings": earnings,
        "deductions": all_deductions,
        "non_cash_benefits": non_cash,
        "employer_contributions": [
            {"code": line.program_code, "label": CONTRIBUTION_LABELS.get(line.program_code, line.program_code), "amount": _money(line.employer_amount)}
            for line in result.contribution_lines
        ],
        "totals": {
            "gross_pay": gross_pay,
            "cash_benefits": cash_benefits,
            "total_earnings": total_earnings,
            "employee_contributions": _money(result.employee_contributions),
            "withholding_tax": _money(result.withholding_tax),
            "other_deductions": _money(result.employee_benefit_deductions),
            "total_deductions": total_deductions,
            "taxable_income": _money(result.taxable_income),
            "employer_contributions": _money(result.employer_contributions),
            "net_pay": net_pay,
        },
    }

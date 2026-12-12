export type PayslipStatus = 'CALCULATED' | 'APPROVED'

export interface PayslipEarning {
  code: string
  label: string
  kind: 'EARNING' | 'TAXABLE_BENEFIT' | 'NON_TAXABLE_BENEFIT'
  minutes: number | null
  multiplier: number | null
  amount: number
}

export interface PayslipDeduction {
  code: string
  label: string
  kind: 'CONTRIBUTION' | 'TAX' | 'LOAN' | 'OTHER_DEDUCTION'
  amount: number
  loanReference: string | null
  remainingBalance: number | null
}

export interface PayslipAmountLine {
  code: string
  label: string
  amount: number
}

export interface Payslip {
  status: PayslipStatus
  isDraft: boolean
  companyName: string
  payrollGroup: { code: string; name: string; payFrequency: string }
  cutoff: {
    id: string
    code: string
    periodStart: string
    periodEnd: string
    payDate: string
    approvedAt: string | null
    calculatedAt: string
  }
  employee: {
    id: string
    employeeNo: string
    fullName: string
    position: string | null
    department: string | null
    tinNo: string | null
    sssNo: string | null
    philhealthNo: string | null
    pagibigNo: string | null
    rateType: string
    baseRate: number | null
    currency: string
  }
  timeSummary: Record<string, number>
  earnings: PayslipEarning[]
  deductions: PayslipDeduction[]
  nonCashBenefits: PayslipAmountLine[]
  employerContributions: PayslipAmountLine[]
  totals: {
    grossPay: number
    cashBenefits: number
    totalEarnings: number
    employeeContributions: number
    withholdingTax: number
    otherDeductions: number
    totalDeductions: number
    taxableIncome: number
    employerContributions: number
    netPay: number
  }
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Raw = Record<string, any>

function num(value: unknown): number {
  const parsed = Number(value ?? 0)
  return Number.isFinite(parsed) ? parsed : 0
}

function nullableNum(value: unknown): number | null {
  return value === null || value === undefined ? null : num(value)
}

export function earningLabel(code: string, labels: Record<string, string> = {}): string {
  if (code === 'MONTHLY_BASE') return 'Basic pay (monthly salary)'
  if (code === 'UNPAID_TIME_DEDUCTION') return 'Less: unpaid time (late/undertime/absence)'
  return labels[code] ?? code.replace(/_/g, ' ').toLowerCase().replace(/^\w/, (char) => char.toUpperCase())
}

export function toPayslip(raw: Raw, labels: Record<string, string> = {}): Payslip {
  const totals = raw.totals ?? {}
  const employee = raw.employee ?? {}
  const cutoff = raw.cutoff ?? {}
  const amountLines = (items: Raw[] | undefined): PayslipAmountLine[] => (items ?? []).map((item) => ({
    code: String(item.code),
    label: String(item.label ?? item.code),
    amount: num(item.amount),
  }))
  return {
    status: raw.status === 'APPROVED' ? 'APPROVED' : 'CALCULATED',
    isDraft: Boolean(raw.is_draft),
    companyName: String(raw.company_name ?? ''),
    payrollGroup: {
      code: String(raw.payroll_group?.code ?? ''),
      name: String(raw.payroll_group?.name ?? ''),
      payFrequency: String(raw.payroll_group?.pay_frequency ?? ''),
    },
    cutoff: {
      id: String(cutoff.id ?? ''),
      code: String(cutoff.code ?? ''),
      periodStart: String(cutoff.period_start ?? ''),
      periodEnd: String(cutoff.period_end ?? ''),
      payDate: String(cutoff.pay_date ?? ''),
      approvedAt: cutoff.approved_at ?? null,
      calculatedAt: String(cutoff.calculated_at ?? ''),
    },
    employee: {
      id: String(employee.id ?? ''),
      employeeNo: String(employee.employee_no ?? ''),
      fullName: String(employee.full_name ?? ''),
      position: employee.position ?? null,
      department: employee.department ?? null,
      tinNo: employee.tin_no ?? null,
      sssNo: employee.sss_no ?? null,
      philhealthNo: employee.philhealth_no ?? null,
      pagibigNo: employee.pagibig_no ?? null,
      rateType: String(employee.rate_type ?? ''),
      baseRate: nullableNum(employee.base_rate),
      currency: String(employee.currency ?? 'PHP'),
    },
    timeSummary: Object.fromEntries(
      Object.entries(raw.time_summary ?? {}).map(([key, value]) => [key, num(value)]),
    ),
    earnings: (raw.earnings ?? []).map((line: Raw) => ({
      code: String(line.code),
      label: String(line.label ?? earningLabel(String(line.code), labels)),
      kind: line.kind,
      minutes: nullableNum(line.minutes),
      multiplier: nullableNum(line.multiplier),
      amount: num(line.amount),
    })),
    deductions: (raw.deductions ?? []).map((line: Raw) => ({
      code: String(line.code),
      label: String(line.label ?? line.code),
      kind: line.kind,
      amount: num(line.amount),
      loanReference: line.loan_reference ?? null,
      remainingBalance: nullableNum(line.remaining_balance),
    })),
    nonCashBenefits: amountLines(raw.non_cash_benefits),
    employerContributions: amountLines(raw.employer_contributions),
    totals: {
      grossPay: num(totals.gross_pay),
      cashBenefits: num(totals.cash_benefits),
      totalEarnings: num(totals.total_earnings),
      employeeContributions: num(totals.employee_contributions),
      withholdingTax: num(totals.withholding_tax),
      otherDeductions: num(totals.other_deductions),
      totalDeductions: num(totals.total_deductions),
      taxableIncome: num(totals.taxable_income),
      employerContributions: num(totals.employer_contributions),
      netPay: num(totals.net_pay),
    },
  }
}

export function formatPeso(amount: number): string {
  const sign = amount < 0 ? '-' : ''
  return `${sign}₱${Math.abs(amount).toLocaleString('en-PH', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

export function formatPayslipHours(minutes: number): string {
  return (minutes / 60).toLocaleString('en-PH', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

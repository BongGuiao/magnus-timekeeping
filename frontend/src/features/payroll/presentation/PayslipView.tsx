import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { Printer, X } from 'lucide-react'
import type { Payslip } from '../domain/payslip'
import { formatPayslipHours, formatPeso } from '../domain/payslip'
import HelpLink from '../../help/HelpLink'
import type { NavView } from '../../../components/dashboard/TopNav'

interface Props {
  load: () => Promise<Payslip>
  onClose: () => void
  onNavigate?: (view: NavView) => void
}

const timeRows: Array<[string, string, 'days' | 'minutes']> = [
  ['scheduled_days', 'Scheduled days', 'days'],
  ['paid_days', 'Paid days', 'days'],
  ['regular_minutes', 'Regular hours', 'minutes'],
  ['late_minutes', 'Late', 'minutes'],
  ['undertime_minutes', 'Undertime', 'minutes'],
  ['absence_minutes', 'Absence', 'minutes'],
  ['paid_leave_minutes', 'Paid leave', 'minutes'],
  ['unpaid_leave_minutes', 'Unpaid leave', 'minutes'],
  ['ordinary_ot_minutes', 'Overtime', 'minutes'],
  ['holiday_minutes', 'Holiday worked', 'minutes'],
  ['unworked_holiday_minutes', 'Holiday (unworked, paid)', 'minutes'],
  ['special_day_minutes', 'Special day worked', 'minutes'],
  ['night_regular_minutes', 'Night differential', 'minutes'],
  ['night_ot_minutes', 'Night differential OT', 'minutes'],
  ['incentive_waived_minutes', 'Incentive excused', 'minutes'],
]

function Row({ label, detail, amount, bold }: { label: string; detail?: string; amount: number; bold?: boolean }) {
  return (
    <div className={`flex justify-between gap-3 py-1 ${bold ? 'font-bold text-slate-900' : 'text-slate-700'}`}>
      <span>
        {label}
        {detail && <span className="block text-[10px] text-slate-500">{detail}</span>}
      </span>
      <span className="whitespace-nowrap tabular-nums">{formatPeso(amount)}</span>
    </div>
  )
}

export function PayslipDocument({ payslip }: { payslip: Payslip }) {
  const { employee, cutoff, totals } = payslip
  const ids = [
    ['TIN', employee.tinNo],
    ['SSS', employee.sssNo],
    ['PhilHealth', employee.philhealthNo],
    ['Pag-IBIG', employee.pagibigNo],
  ].filter((entry): entry is [string, string] => Boolean(entry[1]))
  return (
    <article className="payslip-document relative mx-auto w-full max-w-[210mm] bg-white p-8 text-xs text-slate-800">
      {payslip.isDraft && (
        <div aria-hidden className="pointer-events-none absolute inset-0 flex items-center justify-center overflow-hidden">
          <span style={{ transform: 'rotate(-30deg)' }} className="select-none text-5xl font-black uppercase tracking-widest text-rose-200/70">DRAFT – not yet approved</span>
        </div>
      )}
      <header className="flex items-start justify-between border-b-2 border-slate-800 pb-3">
        <div>
          <h2 className="text-lg font-bold uppercase text-slate-900">{payslip.companyName}</h2>
          <p className="text-slate-600">{payslip.payrollGroup.name} ({payslip.payrollGroup.code})</p>
        </div>
        <div className="text-right">
          <p className="text-base font-bold tracking-wide text-slate-900">PAYSLIP</p>
          <p>Cutoff {cutoff.code}</p>
          <p>{cutoff.periodStart} to {cutoff.periodEnd}</p>
          <p>Pay date: {cutoff.payDate}</p>
          <p className={payslip.isDraft ? 'font-bold text-rose-700' : 'font-semibold text-emerald-700'}>
            {payslip.isDraft ? 'DRAFT – not yet approved' : 'Approved'}
          </p>
        </div>
      </header>

      <section className="grid grid-cols-2 gap-x-6 gap-y-1 border-b border-slate-200 py-3">
        <p><span className="text-slate-500">Employee:</span> <b>{employee.fullName}</b></p>
        <p><span className="text-slate-500">Employee no.:</span> {employee.employeeNo}</p>
        {employee.department && <p><span className="text-slate-500">Department:</span> {employee.department}</p>}
        {employee.position && <p><span className="text-slate-500">Position:</span> {employee.position}</p>}
        <p>
          <span className="text-slate-500">Rate:</span> {employee.baseRate === null ? '—' : formatPeso(employee.baseRate)}
          {' '}({employee.rateType.toLowerCase()})
        </p>
        {ids.map(([label, value]) => (
          <p key={label}><span className="text-slate-500">{label}:</span> {value}</p>
        ))}
      </section>

      <section className="border-b border-slate-200 py-3">
        <h3 className="mb-1 font-bold uppercase text-slate-600">Time summary</h3>
        <div className="grid grid-cols-3 gap-x-6">
          {timeRows
            .filter(([key]) => key === 'scheduled_days' || key === 'paid_days' || (payslip.timeSummary[key] ?? 0) > 0)
            .map(([key, label, unit]) => (
              <p key={key} className="flex justify-between">
                <span className="text-slate-500">{label}</span>
                <span className="tabular-nums">
                  {unit === 'days' ? (payslip.timeSummary[key] ?? 0).toLocaleString('en-PH') : `${formatPayslipHours(payslip.timeSummary[key] ?? 0)} h`}
                </span>
              </p>
            ))}
        </div>
      </section>

      <section className="grid grid-cols-2 gap-6 py-3">
        <div>
          <h3 className="mb-1 border-b border-slate-300 font-bold uppercase text-slate-600">Earnings</h3>
          {payslip.earnings.map((line) => (
            <Row
              key={`${line.kind}-${line.code}`}
              label={line.label}
              detail={line.kind === 'EARNING'
                ? (line.minutes ? `${formatPayslipHours(line.minutes)} h × ${line.multiplier ?? 1}` : undefined)
                : line.kind === 'TAXABLE_BENEFIT' ? 'Taxable allowance' : 'Non-taxable allowance'}
              amount={line.amount}
            />
          ))}
          <div className="mt-1 border-t border-slate-300">
            <Row label="Gross pay" amount={totals.grossPay} />
            <Row label="Total earnings" amount={totals.totalEarnings} bold />
          </div>
        </div>
        <div>
          <h3 className="mb-1 border-b border-slate-300 font-bold uppercase text-slate-600">Deductions</h3>
          {payslip.deductions.map((line) => (
            <Row
              key={`${line.kind}-${line.code}`}
              label={line.label}
              detail={line.remainingBalance !== null
                ? `${line.loanReference ? `${line.loanReference} · ` : ''}Balance ${formatPeso(line.remainingBalance)}`
                : undefined}
              amount={line.amount}
            />
          ))}
          <div className="mt-1 border-t border-slate-300">
            <Row label="Total deductions" amount={totals.totalDeductions} bold />
          </div>
        </div>
      </section>

      <section className="grid grid-cols-2 gap-6 border-t-2 border-slate-800 pt-3">
        <div className="text-[11px] text-slate-600">
          <p className="flex justify-between"><span>Taxable income</span><span className="tabular-nums">{formatPeso(totals.taxableIncome)}</span></p>
          {payslip.employerContributions.length > 0 && (
            <div className="mt-2">
              <p className="font-semibold">Employer contributions (for information)</p>
              {payslip.employerContributions.map((line) => (
                <p key={line.code} className="flex justify-between"><span>{line.label}</span><span className="tabular-nums">{formatPeso(line.amount)}</span></p>
              ))}
            </div>
          )}
          {payslip.nonCashBenefits.length > 0 && (
            <div className="mt-2">
              <p className="font-semibold">Non-cash benefits (not paid out)</p>
              {payslip.nonCashBenefits.map((line) => (
                <p key={line.code} className="flex justify-between"><span>{line.label}</span><span className="tabular-nums">{formatPeso(line.amount)}</span></p>
              ))}
            </div>
          )}
        </div>
        <div className="rounded-lg border-2 border-slate-800 p-3">
          <p className="flex justify-between"><span>Total earnings</span><span className="tabular-nums">{formatPeso(totals.totalEarnings)}</span></p>
          <p className="flex justify-between"><span>Less total deductions</span><span className="tabular-nums">{formatPeso(totals.totalDeductions)}</span></p>
          <p className="mt-2 flex items-baseline justify-between border-t border-slate-300 pt-2">
            <span className="text-sm font-bold uppercase">Net pay</span>
            <span className="text-2xl font-black tabular-nums text-slate-900">{formatPeso(totals.netPay)}</span>
          </p>
        </div>
      </section>
      <p className="mt-6 text-center text-[10px] text-slate-400">
        System-generated payslip · Calculated {cutoff.calculatedAt ? new Date(cutoff.calculatedAt).toLocaleString() : '—'}
      </p>
    </article>
  )
}

export default function PayslipModal({ load, onClose, onNavigate }: Props) {
  const [payslip, setPayslip] = useState<Payslip | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let current = true
    load()
      .then((result) => { if (current) setPayslip(result) })
      .catch((cause: unknown) => { if (current) setError(cause instanceof Error ? cause.message : 'Could not load the payslip.') })
    return () => { current = false }
  }, [load])

  useEffect(() => {
    document.body.classList.add('payslip-printing')
    return () => document.body.classList.remove('payslip-printing')
  }, [])

  return createPortal(
    <div role="dialog" aria-modal="true" aria-label="Payslip" className="payslip-overlay fixed inset-0 z-50 overflow-y-auto bg-slate-900/60 p-4">
      <div className="payslip-print-root mx-auto max-w-[230mm] rounded-xl bg-slate-100 p-4 shadow-xl">
        <div className="no-print mb-3 flex items-center justify-end gap-2">
          <HelpLink section="15.3" onNavigate={onNavigate} />
          <button
            type="button"
            onClick={() => window.print()}
            disabled={!payslip}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
          >
            <Printer className="h-4 w-4" /> Print
          </button>
          <button type="button" onClick={onClose} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700">
            <X className="h-4 w-4" /> Close
          </button>
        </div>
        {error && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</p>}
        {!error && !payslip && <p role="status" className="px-4 py-6 text-sm text-slate-500">Loading payslip…</p>}
        {payslip && <PayslipDocument payslip={payslip} />}
      </div>
    </div>,
    document.body,
  )
}

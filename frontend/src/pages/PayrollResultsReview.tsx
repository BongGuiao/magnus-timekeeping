import { useCallback, useEffect, useState } from 'react'
import TopNav from '../components/dashboard/TopNav'
import type { NavView } from '../components/dashboard/TopNav'
import { useLogout } from '../hooks/useLogout'
import {
  fetchOrganizationPayrollCutoffResults,
  fetchMyPayrollCutoffResults,
  fetchMyTeamPayrollCutoffResults,
} from '../lib/payrollCutoffApi'
import type { EmployeeCutoffResult } from '../lib/payrollCutoffApi'
import { getSelectedDashboardRole } from '../types/role'
import { fetchMyPayslip } from '../features/payroll/infrastructure/payslipApi'
import PayslipModal from '../features/payroll/presentation/PayslipView'

interface Props {
  employeeName: string
  onNavigate?: (view: NavView) => void
  onLoggedOut?: () => void
}

function formatMinutes(minutes: number) {
  return `${(minutes / 60).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} hr`
}

function ResultTable({ rows, onViewPayslip }: { rows: EmployeeCutoffResult[]; onViewPayslip?: (cutoffId: string) => void }) {
  if (rows.length === 0) {
    return <p className="px-5 py-6 text-sm text-slate-500">No payroll calculations to review.</p>
  }
  return (
    <div className="overflow-x-auto">
      <table className="min-w-[1900px] w-full text-left text-xs">
        <thead className="bg-slate-50 text-xs uppercase text-slate-500">
          <tr>
            <th className="px-3 py-3">Employee</th>
            <th className="px-3 py-3">Scheduled days</th>
            <th className="px-3 py-3">Paid days</th>
            <th className="px-3 py-3">Regular</th>
            <th className="px-3 py-3">Late</th>
            <th className="px-3 py-3">Undertime</th>
            <th className="px-3 py-3">Absence</th>
            <th className="px-3 py-3">Paid leave</th>
            <th className="px-3 py-3">Unpaid leave</th>
            <th className="px-3 py-3">Ordinary OT</th>
            <th className="px-3 py-3">Official business</th>
            <th className="px-3 py-3">Rest day</th>
            <th className="px-3 py-3">Rest day OT</th>
            <th className="px-3 py-3">Special day</th>
            <th className="px-3 py-3">Special day OT</th>
            <th className="px-3 py-3">Holiday</th>
            <th className="px-3 py-3">Holiday OT</th>
            <th className="px-3 py-3">Regular holiday rest</th>
            <th className="px-3 py-3">Regular holiday rest OT</th>
            <th className="px-3 py-3">Double holiday rest</th>
            <th className="px-3 py-3">Double holiday rest OT</th>
            <th className="px-3 py-3">Special holiday rest</th>
            <th className="px-3 py-3">Special holiday rest OT</th>
            <th className="px-3 py-3">Night regular</th>
            <th className="px-3 py-3">Night OT</th>
            <th className="px-3 py-3">Exceptions</th>
            <th className="px-3 py-3">Cutoff status</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {rows.map((row) => {
            return (
              <tr key={row.id}>
                <td className="whitespace-nowrap px-3 py-3">
                  <p className="font-medium text-slate-800">{row.employee_name || 'Employee name unavailable'}</p>
                  <p className="mt-1 text-[11px] text-slate-500">
                    {row.cutoff_code ? `Cutoff ${row.cutoff_code}` : `Cutoff ${row.cutoff_id}`}
                  </p>
                  {row.period_start && row.period_end && (
                    <p className="text-[11px] text-slate-500">{row.period_start} → {row.period_end}</p>
                  )}
                  {onViewPayslip && row.cutoff_locked_at && (
                    <button
                      type="button"
                      onClick={() => onViewPayslip(row.cutoff_id)}
                      className="mt-2 rounded-md border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100"
                    >
                      View payslip
                    </button>
                  )}
                </td>
                <td className="px-3 py-3">{row.scheduled_days.toLocaleString()}</td>
                <td className="px-3 py-3">{row.paid_days.toLocaleString()}</td>
                <td className="px-3 py-3">{formatMinutes(row.regular_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.late_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.undertime_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.absence_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.paid_leave_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.unpaid_leave_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.ordinary_ot_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.official_business_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.rest_day_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.rest_day_ot_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.special_day_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.special_day_ot_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.holiday_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.holiday_ot_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.holiday_rest_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.holiday_rest_ot_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.double_holiday_rest_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.double_holiday_rest_ot_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.special_rest_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.special_rest_ot_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.night_regular_minutes)}</td>
                <td className="px-3 py-3">{formatMinutes(row.night_ot_minutes)}</td>
                <td className="px-3 py-3">{row.exception_count}</td>
                <td className="px-3 py-3">
                  {row.cutoff_locked_at
                    ? 'Payroll locked'
                    : row.attendance_finalized_at
                      ? 'Attendance finalized'
                      : 'Attendance open'}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export default function PayrollResultsReview({ employeeName, onNavigate, onLoggedOut }: Props) {
  const { logout } = useLogout({ onLoggedOut })
  const selectedRole = getSelectedDashboardRole()
  const reportScope = selectedRole === 'employee'
    ? 'own'
    : selectedRole === 'supervisor'
      ? 'team'
      : 'organization'
  const scopeTitle = reportScope === 'own'
    ? 'My calculations'
    : reportScope === 'team'
      ? 'My team’s calculations'
      : 'Organization calculations'
  const [results, setResults] = useState<EmployeeCutoffResult[]>([])
  const [selectedCutoffId, setSelectedCutoffId] = useState('latest')
  const [selectedGroup, setSelectedGroup] = useState('all')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [payslipCutoffId, setPayslipCutoffId] = useState<string | null>(null)
  const loadPayslip = useCallback(() => fetchMyPayslip(payslipCutoffId ?? ''), [payslipCutoffId])

  const cutoffs = Array.from(
    new Map(
      results.map((row) => [
        row.cutoff_id,
        {
          id: row.cutoff_id,
          code: row.cutoff_code || row.cutoff_id,
          periodStart: row.period_start,
          periodEnd: row.period_end,
        },
      ]),
    ).values(),
  ).sort((left, right) => (right.periodEnd ?? '').localeCompare(left.periodEnd ?? ''))
  const operationalGroups = Array.from(
    new Map(
      results
        .filter(
          (row): row is EmployeeCutoffResult & { operational_group: string } =>
            row.operational_group !== null,
        )
        .map((row) => [
          row.operational_group,
          { id: row.operational_group, name: row.operational_group },
        ]),
    ).values(),
  ).sort((left, right) => left.name.localeCompare(right.name))
  const effectiveCutoffId = selectedCutoffId === 'latest'
    ? cutoffs[0]?.id ?? 'all'
    : selectedCutoffId
  const filteredResults = results.filter((row) => (
    (effectiveCutoffId === 'all' || row.cutoff_id === effectiveCutoffId)
    && (
      reportScope === 'own'
      || selectedGroup === 'all'
      || row.operational_group === selectedGroup
    )
  ))

  const loadResults = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const data = reportScope === 'own'
        ? await fetchMyPayrollCutoffResults()
        : reportScope === 'team'
          ? await fetchMyTeamPayrollCutoffResults()
          : await fetchOrganizationPayrollCutoffResults()
      setResults(data)
      setSelectedCutoffId('latest')
      setSelectedGroup('all')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not load payroll results for review.')
    } finally {
      setLoading(false)
    }
  }, [reportScope])

  useEffect(() => {
    void loadResults()
  }, [loadResults])

  return (
    <div className="min-h-screen bg-slate-50">
      <TopNav employeeName={employeeName} activeView="payroll-review" onNavigate={onNavigate} onSignOut={logout} />
      <main className="flex w-full flex-col gap-5 px-4 py-6 sm:px-6 lg:px-8">
        <header className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold text-slate-900">Payroll Calculation Review</h1>
            <p className="mt-1 text-xs text-slate-600">View-only cutoff totals. Attendance is frozen once the cutoff's attendance deadline passes, and HR approves the final payroll.</p>
          </div>
          <button
            type="button"
            onClick={() => onNavigate?.('dashboard')}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700"
          >
            Back to dashboard
          </button>
        </header>
        {error && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</p>}
        <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-200 px-5 py-3">
            <h2 className="text-sm font-bold text-slate-900">{scopeTitle}</h2>
            <p className="text-xs text-slate-500">View-only cutoff totals. Raise corrections with HR before the cutoff's attendance deadline.</p>
            <div className="mt-3 flex flex-wrap gap-3">
              <label className="flex flex-col gap-1 text-xs font-medium text-slate-600">
                Cut-off
                <select
                  value={effectiveCutoffId}
                  onChange={(event) => setSelectedCutoffId(event.target.value)}
                  disabled={cutoffs.length === 0}
                  className="min-w-56 rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800"
                >
                  <option value="all">All cut-offs</option>
                  {cutoffs.map((cutoff) => (
                    <option key={cutoff.id} value={cutoff.id}>
                      {cutoff.code} ({cutoff.periodStart ?? '—'} to {cutoff.periodEnd ?? '—'})
                    </option>
                  ))}
                </select>
              </label>
              {reportScope !== 'own' && (
                <label className="flex flex-col gap-1 text-xs font-medium text-slate-600">
                  Group
                  <select
                    value={selectedGroup}
                    onChange={(event) => setSelectedGroup(event.target.value)}
                    disabled={operationalGroups.length === 0}
                    className="min-w-56 rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800"
                  >
                    <option value="all">All groups</option>
                    {operationalGroups.map((group) => (
                      <option key={group.id} value={group.id}>{group.name}</option>
                    ))}
                  </select>
                </label>
              )}
            </div>
          </div>
          {loading ? <p role="status" className="px-5 py-6 text-xs text-slate-500">Loading results…</p> : (
            <ResultTable
              rows={filteredResults}
              onViewPayslip={reportScope === 'own' ? setPayslipCutoffId : undefined}
            />
          )}
        </section>
        {payslipCutoffId && (
          <PayslipModal load={loadPayslip} onClose={() => setPayslipCutoffId(null)} onNavigate={onNavigate} />
        )}
      </main>
    </div>
  )
}

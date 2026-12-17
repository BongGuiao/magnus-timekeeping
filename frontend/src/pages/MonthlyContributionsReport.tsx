import { useEffect, useRef, useState } from 'react'
import TopNav from '../components/dashboard/TopNav'
import type { NavView } from '../components/dashboard/TopNav'
import { useLogout } from '../hooks/useLogout'
import { getAvailableRoleCodes } from '../types/role'
import {
  fetchMonthlyContributions,
  type ContributionPayrollGroup,
  type MonthlyContributionReport,
} from '../lib/monthlyContributionReportApi'
import {
  CONTRIBUTION_VIEWS,
  contributionColumns,
  contributionIdentifierColumns,
  monthlyContributionCsv,
  type ContributionView,
} from '../lib/monthlyContributionCsv'

interface Props {
  employeeName: string
  onNavigate?: (view: NavView) => void
  onLoggedOut?: () => void
}

function isHrAdmin(): boolean {
  return getAvailableRoleCodes().some((role) => role.trim().toUpperCase() === 'HR_ADMIN')
}

function formatAmount(value: string | null): string {
  return value === null
    ? 'Incomplete'
    : new Intl.NumberFormat('en-PH', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(Number(value))
}

function MonthlyContributionsReport({ employeeName, onNavigate, onLoggedOut }: Props) {
  const { logout } = useLogout({ onLoggedOut })
  const today = new Date(new Date().toLocaleString('en-US', { timeZone: 'Asia/Manila' }))
  const [year, setYear] = useState(today.getFullYear())
  const [month, setMonth] = useState(today.getMonth() + 1)
  const [payrollGroupId, setPayrollGroupId] = useState('')
  const [groups, setGroups] = useState<ContributionPayrollGroup[]>([])
  const [view, setView] = useState<ContributionView>('All programs')
  const [allowed, setAllowed] = useState(isHrAdmin)
  const [report, setReport] = useState<MonthlyContributionReport | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const requestVersion = useRef(0)
  const columns = contributionColumns(view)
  const identifierColumns = contributionIdentifierColumns(view)

  function clearReport() {
    requestVersion.current += 1
    setReport(null)
    setLoading(false)
    setError(null)
  }

  useEffect(() => {
    const roleChanged = () => {
      clearReport()
      setGroups([])
      setPayrollGroupId('')
      setAllowed(isHrAdmin())
    }
    window.addEventListener('dashboard-role-change', roleChanged)
    return () => {
      requestVersion.current += 1
      window.removeEventListener('dashboard-role-change', roleChanged)
    }
  }, [])

  async function generateReport() {
    if (!allowed) {
      setError('Only HR Admins can view this report.')
      return
    }
    const version = ++requestVersion.current
    setLoading(true)
    setError(null)
    setReport(null)
    try {
      const result = await fetchMonthlyContributions(year, month, payrollGroupId)
      if (version !== requestVersion.current) return
      setReport(result)
      setGroups(result.payroll_groups)
    } catch (loadError: unknown) {
      if (version === requestVersion.current) {
        setError(loadError instanceof Error ? loadError.message : 'Could not load monthly contributions.')
      }
    } finally {
      if (version === requestVersion.current) setLoading(false)
    }
  }

  function exportReport() {
    if (!report || !allowed) return
    setError(null)
    try {
      const blob = new Blob([monthlyContributionCsv(report, view)], { type: 'text/csv;charset=utf-8;' })
      const url = URL.createObjectURL(blob)
      try {
        const link = document.createElement('a')
        link.href = url
        link.download = `monthly-contributions-${report.year}-${String(report.month).padStart(2, '0')}-${view.replaceAll(' ', '-').toLowerCase()}.csv`
        document.body.appendChild(link)
        link.click()
        link.remove()
      } finally {
        window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      }
    } catch (exportError: unknown) {
      setError(exportError instanceof Error ? exportError.message : 'Could not export monthly contributions.')
    }
  }

  const inputClass = 'mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2'
  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <style>{`
        @media print {
          @page { size: landscape; margin: 10mm; }
          body * { visibility: hidden !important; }
          .monthly-contributions-print, .monthly-contributions-print * { visibility: visible !important; }
          .monthly-contributions-print { position: absolute; inset: 0; width: 100%; font-size: 10px; }
          .monthly-contributions-print .report-table { overflow: visible; }
          .monthly-contributions-print table { font-size: 9px; }
          .monthly-contributions-print th, .monthly-contributions-print td { padding: 4px; }
          .monthly-contributions-print th, .monthly-contributions-print .report-identifier { white-space: normal; overflow-wrap: anywhere; }
          .monthly-contributions-print tr { break-inside: avoid; }
        }
      `}</style>
      <div className="print:hidden">
        <TopNav employeeName={employeeName} activeView="monthly-contributions" onNavigate={onNavigate} onSignOut={logout} />
      </div>
      <main className="w-full px-4 py-8 sm:px-6 lg:px-8">
        <header className="mb-6 print:hidden">
          <h1 className="text-2xl font-bold">Monthly Contributions and Withholding Tax</h1>
          <p className="mt-1 text-sm text-slate-600">HR Admin only. Company is determined by your active employee assignment and cannot be selected.</p>
        </header>
        {!allowed ? <p role="alert" className="text-red-700">Only HR Admins can view this report.</p> : (
          <>
            <form
              className="mb-6 flex flex-wrap items-end gap-4 rounded-xl border border-slate-200 bg-white p-4 print:hidden"
              onSubmit={(event) => { event.preventDefault(); void generateReport() }}
            >
              <label className="text-sm font-medium">Year
                <input type="number" min={1900} max={9999} required value={year} className={inputClass}
                  onChange={(event) => { clearReport(); setYear(Number(event.target.value)) }} />
              </label>
              <label className="text-sm font-medium">Payment month
                <select value={month} className={inputClass}
                  onChange={(event) => { clearReport(); setMonth(Number(event.target.value)) }}>
                  {Array.from({ length: 12 }, (_, index) => (
                    <option key={index + 1} value={index + 1}>{new Date(2026, index, 1).toLocaleString('en-PH', { month: 'long' })}</option>
                  ))}
                </select>
              </label>
              <label className="text-sm font-medium">Payroll group
                <select value={payrollGroupId} className={inputClass}
                  onChange={(event) => { clearReport(); setPayrollGroupId(event.target.value) }}>
                  <option value="">All payroll groups</option>
                  {groups.map((group) => <option key={group.id} value={group.id}>{group.name}</option>)}
                </select>
              </label>
              <label className="text-sm font-medium">Report view
                <select value={view} className={inputClass} onChange={(event) => {
                  const selected = CONTRIBUTION_VIEWS.find((item) => item === event.target.value)
                  if (selected) setView(selected)
                }}>
                  {CONTRIBUTION_VIEWS.map((item) => <option key={item} value={item}>{item}</option>)}
                </select>
              </label>
              <button type="submit" disabled={loading} className="rounded-lg bg-blue-700 px-4 py-2 font-semibold text-white disabled:opacity-60">
                {loading ? 'Loading...' : 'Generate report'}
              </button>
              <button type="button" disabled={!report || loading} onClick={exportReport}
                className="rounded-lg border border-slate-300 px-4 py-2 disabled:opacity-50">Export CSV</button>
              <button type="button" disabled={!report || loading} onClick={() => window.print()}
                className="rounded-lg border border-slate-300 px-4 py-2 disabled:opacity-50">Print</button>
            </form>
            {error && <p role="alert" className="mb-4 text-red-700 print:hidden">{error}</p>}
            {report && (
              <section className="monthly-contributions-print rounded-xl border border-slate-200 bg-white p-4">
                <h2 className="text-lg font-bold">{report.company_name}</h2>
                <p className="mt-1 font-semibold">Monthly Contributions and Withholding Tax - {report.year}-{String(report.month).padStart(2, '0')} - {view}</p>
                <p className="text-sm">{report.payroll_groups.find((group) => group.id === report.payroll_group_id)?.name ?? 'All payroll groups'}</p>
                <p className="mt-2 text-sm text-slate-600">
                  PHP. EE = employee share; ER = employer share (not deducted from employee pay).
                  Saved current READY results from locked payroll cutoffs by pay date, plus withholding tax from PAID off-cycle runs by actual payment date.
                  This is a payroll summary, not proof of remittance or an agency filing form.
                  Identifiers reflect current employee personal details; missing numbers are shown as Not recorded.
                </p>
                {report.employees.some((employee) => employee.warnings.length > 0) && (
                  <p role="alert" className="my-3 rounded-lg border border-amber-400 bg-amber-50 p-3 text-sm text-amber-900">
                    Incomplete source data. Affected employee amounts and monthly totals are marked Incomplete, not zero. Review the warnings below.
                  </p>
                )}
                <div className="report-table mt-4 overflow-x-auto">
                  <table className="w-full border-collapse text-sm">
                    <thead className="bg-slate-100">
                      <tr>
                        <th scope="col" className="p-3 text-left">Employee no.</th>
                        <th scope="col" className="p-3 text-left">Employee</th>
                        {identifierColumns.map((column) => <th key={column.key} scope="col" className="whitespace-nowrap p-3 text-left">{column.label}</th>)}
                        {columns.map((column) => <th key={column.key} scope="col" className="whitespace-nowrap p-3 text-right">{column.label}</th>)}
                        <th scope="col" className="p-3 text-left">Warnings</th>
                      </tr>
                    </thead>
                    <tbody>
                      {report.employees.map((employee) => (
                        <tr key={employee.employee_id} className="border-t border-slate-200">
                          <td className="p-3">{employee.employee_no}</td>
                          <td className="p-3">{employee.employee_name}</td>
                          {identifierColumns.map((column) => <td key={column.key} className="report-identifier whitespace-nowrap p-3">{employee[column.key] ?? 'Not recorded'}</td>)}
                          {columns.map((column) => <td key={column.key} className="whitespace-nowrap p-3 text-right tabular-nums">{formatAmount(employee[column.key])}</td>)}
                          <td className="p-3 text-xs text-amber-900">{employee.warnings.join(' ')}</td>
                        </tr>
                      ))}
                      {report.employees.length === 0 && <tr><td colSpan={columns.length + identifierColumns.length + 3} className="p-6 text-center text-slate-600">No eligible payroll results for this payment month.</td></tr>}
                    </tbody>
                    <tfoot className="border-t-2 border-slate-300 bg-slate-100 font-semibold">
                      <tr>
                        <th scope="row" colSpan={identifierColumns.length + 2} className="p-3 text-left">Totals</th>
                        {columns.map((column) => <td key={column.key} className="whitespace-nowrap p-3 text-right tabular-nums">{formatAmount(report.totals[column.key])}</td>)}
                        <td />
                      </tr>
                    </tfoot>
                  </table>
                </div>
              </section>
            )}
          </>
        )}
      </main>
    </div>
  )
}

export default MonthlyContributionsReport

import { useEffect, useRef, useState } from 'react'
import TopNav, { type NavView } from '../components/dashboard/TopNav'
import SortHeader from '../components/common/SortHeader'
import { useLogout } from '../hooks/useLogout'
import { formatManilaDateTime } from '../lib/officialBusinessApi'
import {
  exportApplicationAudit, exportApplicationCategories, fetchApplicationAudit, fetchApplicationAuditDetail,
  type ApplicationAuditDetail, type ApplicationAuditFilters, type ApplicationAuditItem,
  type ApplicationAuditReport, type ApplicationCategory, type ApplicationDetailField,
  type ApplicationStatus, type MonthBasis, type ApplicationAuditSort,
} from '../lib/applicationAuditApi'
import type { AuditSortDirection } from '../lib/auditCsv'

interface Props {
  employeeName: string
  onNavigate?: (view: NavView) => void
  onLoggedOut?: () => void
}

const categories: Array<[ApplicationCategory, string]> = [
  ['ALL', 'All filings'], ['OT', 'OT / rest-day filing'], ['OB', 'Official business (OB)'],
  ['CORRECTION', 'Attendance correction'], ['LEAVE', 'Leave'], ['EMERGENCY', 'Emergency schedule'],
  ['INCENTIVE', 'Early-out incentive'], ['SCHEDULE_UPLOAD', 'Schedule upload'],
  ['INVALID_ATTENDANCE', 'Invalid attendance review'],
]
const basisLabels: Record<MonthBasis, string> = {
  SUBMISSION: 'Submission month', DECISION: 'Decision month', WORK: 'Applicable work month',
}
const basisHelp: Record<MonthBasis, string> = {
  SUBMISSION: 'Applications by their first recorded submission month. Older records without a submission time use their creation month and are clearly marked.',
  DECISION: 'Applications with a recorded approval or rejection in this month. Each application is counted once, even if reviewed several times.',
  WORK: 'Applications covering work dates in this month, even if filed earlier.',
}
const actionLabels: Record<string, string> = {
  CREATED: 'Record created', SUBMITTED: 'Submitted for approval', EDITED: 'Application edited',
  APPROVED: 'Approved', REJECTED: 'Rejected', RETURNED: 'Returned for approval', CANCELLED: 'Cancelled', DELETED: 'Deleted', ARCHIVED: 'Archived',
}
const initialFilters = (): ApplicationAuditFilters => ({
  month: new Date(Date.now() + 8 * 60 * 60 * 1000).toISOString().slice(0, 7),
  category: 'ALL', basis: 'SUBMISSION', employeeCode: '', reviewerCode: '',
})
const fieldClass = 'mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm'
const columns: Array<[ApplicationAuditSort, string]> = [
  ['employee_name', 'Employee'], ['reference', 'Filing / reference'], ['work_from', 'Work dates'],
  ['filing_month_at', 'Filed'], ['status', 'Recorded status'], ['reviewer', 'Reviewer'], ['decision_at', 'Decision time'],
]
const time = (value: string | null) => value ? formatManilaDateTime(value) : 'Not recorded'
const statusLabel = (value: string) => value.toLowerCase().replaceAll('_', ' ')
const detailValue = (field: ApplicationDetailField) => field.value === null ? 'Not recorded'
  : field.kind === 'datetime' ? time(field.value) : field.value

export default function ApplicationAudit({ employeeName, onNavigate, onLoggedOut }: Props) {
  const { logout } = useLogout({ onLoggedOut })
  const [filters, setFilters] = useState(initialFilters)
  const [applied, setApplied] = useState(initialFilters)
  const [report, setReport] = useState<ApplicationAuditReport | null>(null)
  const [status, setStatus] = useState<ApplicationStatus | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [detail, setDetail] = useState<ApplicationAuditDetail | null>(null)
  const [loadingDetail, setLoadingDetail] = useState(false)
  const [detailError, setDetailError] = useState('')
  const [historyItem, setHistoryItem] = useState<ApplicationAuditItem | null>(null)
  const [sortBy, setSortBy] = useState<ApplicationAuditSort>('filing_month_at')
  const [direction, setDirection] = useState<AuditSortDirection>('desc')
  const [exporting, setExporting] = useState<'applications' | 'categories' | null>(null)
  const historyDialog = useRef<HTMLDialogElement>(null)
  const requests = useRef({ report: 0, detail: 0 })

  useEffect(() => {
    const tracker = requests.current
    return () => { tracker.report++; tracker.detail++ }
  }, [])

  useEffect(() => {
    if (!historyItem || !historyDialog.current) return
    const dialog = historyDialog.current
    const previousOverflow = document.body.style.overflow
    dialog.showModal()
    document.body.style.overflow = 'hidden'
    return () => {
      dialog.close()
      document.body.style.overflow = previousOverflow
    }
  }, [historyItem])

  function closeHistory() {
    requests.current.detail++
    setHistoryItem(null)
    setDetail(null)
    setDetailError('')
    setLoadingDetail(false)
  }

  async function load(next: ApplicationAuditFilters, nextStatus: ApplicationStatus | null = null, page = 1, nextSort = sortBy, nextDirection = direction) {
    const tracker = requests.current
    const id = ++tracker.report
    tracker.detail++
    setLoading(true)
    setError('')
    setDetail(null)
    setDetailError('')
    setLoadingDetail(false)
    setHistoryItem(null)
    try {
      const result = await fetchApplicationAudit(next, nextStatus, page, nextSort, nextDirection)
      if (id === tracker.report) {
        setReport(result)
        setApplied(next)
        setStatus(nextStatus)
        setSortBy(nextSort)
        setDirection(nextDirection)
      }
    } catch (cause) {
      if (id === tracker.report) {
        setReport(null)
        setError(cause instanceof Error ? cause.message : 'Could not load application analytics.')
      }
    } finally {
      if (id === tracker.report) setLoading(false)
    }
  }

  async function exportCsv(categorySummary = false) {
    if (!report || loading || exporting) return
    setExporting(categorySummary ? 'categories' : 'applications')
    setError('')
    try {
      if (categorySummary) await exportApplicationCategories(applied)
      else await exportApplicationAudit(applied, status, sortBy, direction)
    }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not export application analytics.') }
    finally { setExporting(null) }
  }

  async function showHistory(item: ApplicationAuditItem) {
    const tracker = requests.current
    const id = ++tracker.detail
    setHistoryItem(item)
    setDetail(null)
    setDetailError('')
    setLoadingDetail(true)
    try {
      const result = await fetchApplicationAuditDetail(item)
      if (id === tracker.detail) setDetail(result)
    } catch (cause) {
      if (id === tracker.detail) setDetailError(cause instanceof Error ? cause.message : 'Could not load application history.')
    } finally {
      if (id === tracker.detail) setLoadingDetail(false)
    }
  }

  return (
    <div className="min-h-screen bg-slate-100 pb-10">
      <TopNav employeeName={employeeName} activeView="application-audit" onNavigate={onNavigate} onSignOut={logout} />
      <main className="mx-auto max-w-7xl space-y-5 px-4 py-6">
        <header>
          <p className="text-xs font-bold uppercase tracking-wide text-indigo-700">AUDIT</p>
          <h1 className="mt-1 text-2xl font-bold text-slate-900">Application Analytics</h1>
          <p className="mt-2 text-sm text-slate-600">See what was filed, who acted and when. Your company access is applied automatically from your current AUDITOR rights.</p>
          <p className="mt-2 text-xs text-slate-500">Audit history has no automatic expiry and is not deleted after 90 days. Full history begins when audit capture is enabled; older actions may be incomplete.</p>
        </header>
        <form onSubmit={(event) => { event.preventDefault(); void load(filters) }} className="rounded-xl border border-slate-200 bg-white p-5">
          <fieldset disabled={loading} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <label className="text-xs font-semibold text-slate-700">Month
              <input required type="month" value={filters.month} onChange={(event) => setFilters({ ...filters, month: event.target.value })} className={fieldClass} />
            </label>
            <label className="text-xs font-semibold text-slate-700">Filing category
              <select value={filters.category} onChange={(event) => setFilters({ ...filters, category: event.target.value as ApplicationCategory })} className={fieldClass}>
                {categories.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
            <label className="text-xs font-semibold text-slate-700">Month basis
              <select value={filters.basis} onChange={(event) => setFilters({ ...filters, basis: event.target.value as MonthBasis })} className={fieldClass}>
                {Object.entries(basisLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
            <label className="text-xs font-semibold text-slate-700">Employee code (optional)
              <input maxLength={30} value={filters.employeeCode} onChange={(event) => setFilters({ ...filters, employeeCode: event.target.value })} placeholder="All employees in your scope" className={fieldClass} />
            </label>
            <label className="text-xs font-semibold text-slate-700">Reviewer code (optional)
              <input maxLength={30} value={filters.reviewerCode} onChange={(event) => setFilters({ ...filters, reviewerCode: event.target.value })} placeholder="Assigned or recorded reviewer" className={fieldClass} />
            </label>
            <div className="flex items-end"><button className="rounded-lg bg-indigo-600 px-5 py-2 text-sm font-semibold text-white">
              {loading ? 'Loading...' : 'Show report'}
            </button></div>
            <p className="text-xs text-slate-500 sm:col-span-2 lg:col-span-3">{basisHelp[filters.basis]}</p>
          </fieldset>
        </form>
        {loading && <p role="status" className="text-sm text-indigo-700">Updating application report...</p>}
        {error && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">{error}</p>}
        {!report && !loading && !error && <p className="rounded-xl border border-dashed border-slate-300 p-8 text-center text-sm text-slate-600">Choose a month and category, then select Show report.</p>}
        {report && <div aria-busy={loading} className={`space-y-5 ${loading ? 'opacity-60' : ''}`}>
          <section className="rounded-xl border border-slate-200 bg-white p-5">
            <h2 className="font-semibold text-slate-900">Report: {report.month} - {basisLabels[report.basis]}</h2>
            <p className="mt-1 text-xs text-slate-500">Authorized companies: {report.companies.join(', ')}. Statuses show the latest state recorded within your company scope, not a frozen month-end snapshot. All times are Philippine time.</p>
            <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-3">
              {([
                ['All applications', report.summary.total, null],
                ['Pending', report.summary.pending, 'PENDING'],
                ['Approved', report.summary.approved, 'APPROVED'],
                ['Rejected', report.summary.rejected, 'REJECTED'],
                ['Cancelled', report.summary.cancelled, 'CANCELLED'],
              ] as const).map(([label, count, filter]) => <button key={label} disabled={loading} onClick={() => void load(applied, filter)}
                className={`rounded-xl border p-4 text-left ${status === filter ? 'border-indigo-500 bg-indigo-50' : 'border-slate-200 bg-slate-50'}`}>
                <span className="block text-xs text-slate-600">{label}</span><span className="mt-1 block text-2xl font-bold text-slate-900">{count}</span>
              </button>)}
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                <p className="text-xs text-slate-600">Average decision turnaround</p>
                <p className="mt-1 text-xl font-bold text-slate-900">{report.summary.average_decision_hours === null ? 'Not available' : `${report.summary.average_decision_hours.toFixed(1)} hours`}</p>
                <p className="mt-1 text-xs text-slate-500">{report.summary.turnaround_samples} applications, from first recorded submission to latest decision.</p>
              </div>
            </div>
            <p className="mt-3 text-xs text-slate-500">Other / archived / deleted: {report.summary.other}. Counts are applications, not hours or days. Click a status card to view its applications.</p>
            {report.summary.submission_time_missing > 0 && <p className="mt-3 rounded-lg bg-amber-50 p-3 text-xs text-amber-900">{report.summary.submission_time_missing} applications lack a recorded submission time. Creation dates may determine their filing month; these records are excluded from turnaround averages.</p>}
          </section>
          <section className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="font-semibold text-slate-900">By filing category</h2>
              <button aria-label="Export filing category summary as CSV" disabled={loading || exporting !== null} onClick={() => void exportCsv(true)} className="rounded-lg border border-indigo-300 px-4 py-2 text-sm font-semibold text-indigo-700 disabled:opacity-50">
                {exporting === 'categories' ? 'Exporting...' : 'Export CSV'}
              </button>
            </div>
            <div className="mt-3 overflow-x-auto"><table className="w-full min-w-[600px] text-left text-sm">
              <thead><tr>{['Category', 'Applications', 'Pending', 'Approved', 'Rejected', 'Cancelled', 'Other'].map((label) => <th key={label} className="border-b px-3 py-2 text-xs text-slate-500">{label}</th>)}</tr></thead>
              <tbody>{report.categories.map((row) => <tr key={row.category} className="border-b border-slate-100">
                <td className="px-3 py-2"><button disabled={loading} onClick={() => { const next = { ...applied, category: row.category }; setFilters(next); void load(next) }} className="font-semibold text-indigo-700 underline">{row.label}</button></td>
                {[row.total, row.pending, row.approved, row.rejected, row.cancelled, row.other].map((value, index) => <td key={index} className="px-3 py-2">{value}</td>)}
              </tr>)}</tbody>
            </table></div>
          </section>
          <section className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="font-semibold text-slate-900">Applications {status ? `- ${statusLabel(status)}` : ''}</h2>
              <button aria-label="Export applications as CSV" disabled={loading || exporting !== null || report.filtered_count === 0} onClick={() => void exportCsv()} className="rounded-lg border border-indigo-300 px-4 py-2 text-sm font-semibold text-indigo-700 disabled:opacity-50">
                {exporting === 'applications' ? 'Exporting...' : 'Export CSV'}
              </button>
            </div>
            <p className="mt-1 text-xs text-slate-500">{report.filtered_count} matching applications. Select View history for reasons, requested details and the approval timeline.</p>
            <p className="mt-1 text-xs text-slate-500">Click a column heading to sort. CSV includes all matching applications, not just this page.</p>
            {report.items.length === 0 ? <p className="py-6 text-sm text-slate-600">No attributable applications match this selection. Missing or ambiguous company attribution is withheld.</p> :
              <div className="mt-4 overflow-x-auto"><table className="w-full min-w-[1100px] text-left text-xs">
                <thead><tr>{columns.map(([key, label]) => <SortHeader key={key} label={label} active={sortBy === key} direction={direction}
                  disabled={loading} className="border-b px-3 py-3 text-slate-500"
                  onClick={() => void load(applied, status, 1, key, sortBy === key && direction === 'asc' ? 'desc' : 'asc')} />)}
                  <th scope="col" className="border-b px-3 py-3 text-slate-500">Details</th></tr></thead>
                <tbody>{report.items.map((item) => <tr key={`${item.resource_type}:${item.id}`} className="border-b border-slate-100 align-top">
                  <td className="px-3 py-3"><p className="font-semibold">{item.employee_name ?? 'Name not recorded'}</p><p>{item.employee_code ?? 'Code not recorded'} - {item.company_code}</p></td>
                  <td className="px-3 py-3"><p>{item.category_label}</p><p className="text-slate-500">{item.reference}</p></td>
                  <td className="px-3 py-3">{item.work_from ?? 'Not recorded'}{item.work_to && item.work_to !== item.work_from ? ` to ${item.work_to}` : ''}</td>
                  <td className="px-3 py-3">{item.submission_time_known ? time(item.submitted_at) : <><p>Submission not recorded</p><p className="mt-1 text-amber-800">Created: {time(item.created_at)}</p></>}</td>
                  <td className="px-3 py-3"><span className="rounded bg-slate-100 px-2 py-1 capitalize">{statusLabel(item.status)}</span>
                    {item.status_recorded_at && <p className="mt-2 text-slate-500">Recorded: {time(item.status_recorded_at)}</p>}</td>
                  <td className="px-3 py-3">{item.assigned_reviewer ?? item.decision_by ?? 'Not recorded'}</td>
                  <td className="px-3 py-3">{time(item.decision_at)}</td>
                  <td className="px-3 py-3"><button disabled={loading} onClick={() => void showHistory(item)} className="font-semibold text-indigo-700 underline">View history</button></td>
                </tr>)}</tbody>
              </table></div>}
            <div className="mt-4 flex items-center justify-between text-sm">
              <button disabled={loading || report.page <= 1} onClick={() => void load(applied, status, report.page - 1)} className="rounded border px-3 py-1 disabled:opacity-40">Previous</button>
              <span>Page {report.page} of {Math.max(1, Math.ceil(report.filtered_count / report.page_size))}</span>
              <button disabled={loading || report.page * report.page_size >= report.filtered_count} onClick={() => void load(applied, status, report.page + 1)} className="rounded border px-3 py-1 disabled:opacity-40">Next</button>
            </div>
          </section>
        </div>}
        <dialog ref={historyDialog} aria-labelledby="application-history-title" aria-busy={loadingDetail}
          onCancel={(event) => { event.preventDefault(); closeHistory() }}
          onKeyDown={(event) => {
            if (event.key === 'Escape') { event.preventDefault(); closeHistory() }
          }}
          className="fixed inset-0 m-auto max-h-[90svh] w-[calc(100vw-2rem)] max-w-5xl overflow-hidden rounded-lg border border-slate-200 bg-white p-0 shadow-2xl backdrop:bg-slate-950/55 backdrop:backdrop-blur-[2px] open:flex open:flex-col">
          {historyItem && <>
            <header className="flex shrink-0 items-start justify-between gap-4 border-b border-t-4 border-slate-200 border-t-indigo-600 px-5 py-3">
              <div className="min-w-0">
                <p className="text-xs font-semibold text-indigo-700">{historyItem.category_label}</p>
                <h2 id="application-history-title" className="mt-1 break-words text-base font-bold text-slate-900">{historyItem.reference} - {historyItem.employee_name ?? 'Name not recorded'}</h2>
                <p className="mt-1 text-xs text-slate-500">Application history. All times are Philippine time.</p>
              </div>
              <button type="button" onClick={closeHistory} className="shrink-0 rounded-md border border-slate-300 px-3 py-1.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500">Close history</button>
            </header>
            <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain break-words p-5">
              {loadingDetail && <p role="status" className="text-sm text-indigo-700">Loading application history...</p>}
              {detailError && <p role="alert" className="rounded-lg bg-rose-50 p-4 text-sm text-rose-800">{detailError}</p>}
              {detail && <>
          <dl className="mt-4 grid gap-4 text-sm sm:grid-cols-2 lg:grid-cols-3">
            {[
              ['Created by', detail.created_by ?? 'Not recorded'], ['Created', time(detail.application.created_at)],
              ['Submitted', time(detail.application.submitted_at)], ['Decision by', detail.application.decision_by ?? 'Not recorded'],
              ['Decision time', time(detail.application.decision_at)], ['Review remarks', detail.review_remarks ?? 'Not recorded'],
            ].map(([label, value]) => <div key={label}><dt className="text-xs text-slate-500">{label}</dt><dd className="mt-1 whitespace-pre-wrap text-slate-900">{value}</dd></div>)}
            {detail.fields.map((field) => <div key={field.label}><dt className="text-xs text-slate-500">{field.label}</dt><dd className="mt-1 whitespace-pre-wrap text-slate-900">{detailValue(field)}</dd></div>)}
          </dl>
          <h3 className="mt-6 font-semibold text-slate-900">Application timeline</h3>
          {!detail.history_complete && <p className="mt-2 rounded-lg bg-amber-50 p-3 text-xs text-amber-900">Earlier actions may not have been recorded. Missing dates, people and remarks are not guessed.</p>}
          {detail.events.length === 0 ? <p className="mt-4 text-sm text-slate-600">No detailed event history was captured for this application. Only the stored facts above are available.</p> :
            <ol className="mt-4 space-y-4 border-l-2 border-indigo-100 pl-5">{detail.events.map((event) => <li key={event.id} className="rounded-lg border border-slate-200 p-4">
              <p className="font-semibold text-slate-900">{actionLabels[event.action] ?? event.action}</p>
              <p className="mt-1 text-xs text-slate-500">{time(event.at)} - {event.actor ?? 'Actor not captured'}{event.actor_code ? ` (${event.actor_code})` : ''}</p>
              {event.previous_status && event.status && event.previous_status !== event.status && <p className="mt-2 text-xs capitalize text-slate-600">{statusLabel(event.previous_status)} -&gt; {statusLabel(event.status)}</p>}
              <p className="mt-2 whitespace-pre-wrap text-sm text-slate-700">{event.reason ?? 'No remarks recorded.'}</p>
              {event.changes.length > 0 && <dl className="mt-3 space-y-2 text-xs">{event.changes.map((field) => <div key={field.label}><dt className="font-semibold">{field.label}</dt><dd className="whitespace-pre-wrap text-slate-600">{detailValue(field)}</dd></div>)}</dl>}
            </li>)}</ol>}
              </>}
            </div>
          </>}
        </dialog>
        <p className="text-xs text-slate-500">Read-only review. All company filtering and analytics are calculated by the backend. This page never approves, rejects or changes an application.</p>
      </main>
    </div>
  )
}

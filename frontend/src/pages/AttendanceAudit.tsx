import { useEffect, useRef, useState, type FormEvent } from 'react'
import TopNav, { type NavView } from '../components/dashboard/TopNav'
import SortHeader from '../components/common/SortHeader'
import { useLogout } from '../hooks/useLogout'
import { formatManilaDateTime } from '../lib/officialBusinessApi'
import { exportAttendanceAudit, fetchAttendanceAudit, type AttendanceAuditResult, type AttendanceAuditSort } from '../lib/attendanceAuditApi'
import type { AuditSortDirection } from '../lib/auditCsv'

interface Props {
  employeeName: string
  onNavigate?: (view: NavView) => void
  onLoggedOut?: () => void
}

const fieldClass = 'mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm'
const pageSize = 50
const columns: Array<[AttendanceAuditSort, string]> = [
  ['punched_at', 'Time / action'], ['outcome', 'Outcome'], ['accuracy_meters', 'GPS / accuracy'],
  ['location_name', 'Work location / channel'], ['distance_from_previous_meters', 'Movement'], ['indicators', 'Review indicators'],
]
const manilaDate = (daysAgo = 0) => new Date(Date.now() + 8 * 60 * 60 * 1000 - daysAgo * 86_400_000).toISOString().slice(0, 10)

export default function AttendanceAudit({ employeeName, onNavigate, onLoggedOut }: Props) {
  const { logout } = useLogout({ onLoggedOut })
  const [employeeCode, setEmployeeCode] = useState('')
  const [fromDate, setFromDate] = useState(() => manilaDate(6))
  const [toDate, setToDate] = useState(() => manilaDate())
  const [review, setReview] = useState<AttendanceAuditResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [page, setPage] = useState(0)
  const [sortBy, setSortBy] = useState<AttendanceAuditSort>('punched_at')
  const [direction, setDirection] = useState<AuditSortDirection>('asc')
  const [exporting, setExporting] = useState(false)
  const request = useRef({ generation: 0 })

  useEffect(() => {
    const tracker = request.current
    return () => { tracker.generation++ }
  }, [])

  async function load(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (loading) return
    setReview(null)
    await loadReview(employeeCode.trim(), fromDate, toDate, sortBy, direction)
  }

  async function loadReview(code: string, from: string, to: string, nextSort: AttendanceAuditSort, nextDirection: AuditSortDirection) {
    const tracker = request.current
    const id = ++tracker.generation
    setLoading(true)
    setError('')
    setPage(0)
    try {
      const result = await fetchAttendanceAudit(code, from, to, nextSort, nextDirection)
      if (id === tracker.generation) {
        setReview(result)
        setSortBy(nextSort)
        setDirection(nextDirection)
      }
    } catch (cause) {
      if (id === tracker.generation) setError(cause instanceof Error ? cause.message : 'Could not load attendance evidence.')
    } finally {
      if (id === tracker.generation) setLoading(false)
    }
  }

  async function exportCsv() {
    if (!review || loading || exporting) return
    setExporting(true)
    setError('')
    try { await exportAttendanceAudit(review, sortBy, direction) }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not export attendance evidence.') }
    finally { setExporting(false) }
  }

  return (
    <div className="min-h-screen bg-slate-100 pb-10">
      <TopNav employeeName={employeeName} activeView="attendance-audit" onNavigate={onNavigate} onSignOut={logout} />
      <main className="mx-auto max-w-7xl space-y-5 px-4 py-6">
        <header>
          <p className="text-xs font-bold uppercase tracking-wide text-indigo-700">AUDIT</p>
          <h1 className="mt-1 text-2xl font-bold text-slate-900">Attendance Patterns</h1>
          <p className="mt-2 text-sm text-slate-600">Your current employee company is applied automatically by the backend using your AUDITOR rights. Times are shown in Philippine time.</p>
        </header>
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          GPS coordinates are client-reported, not proof of physical presence. Repeated coordinates are normal at a fixed workplace.
          Review indicators are calculated by the backend and never automatically reject or change attendance.
          Mock-location detection is not available in existing records.
        </div>
        <form onSubmit={(event) => void load(event)} className="rounded-xl border border-slate-200 bg-white p-5">
          <fieldset disabled={loading || exporting} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <label className="text-xs font-semibold text-slate-700">Employee code
              <input required maxLength={50} value={employeeCode} onChange={(event) => { setEmployeeCode(event.target.value); setReview(null) }} className={fieldClass} />
            </label>
            <label className="text-xs font-semibold text-slate-700">From date
              <input required type="date" value={fromDate} onChange={(event) => { setFromDate(event.target.value); setReview(null) }} className={fieldClass} />
            </label>
            <label className="text-xs font-semibold text-slate-700">To date
              <input required type="date" value={toDate} onChange={(event) => { setToDate(event.target.value); setReview(null) }} className={fieldClass} />
            </label>
            <div className="sm:col-span-2 lg:col-span-3">
              <button className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
                {loading ? 'Loading...' : 'Review attendance'}
              </button>
              <span className="ml-3 text-xs text-slate-500">Up to 90 days for one employee. Narrow the range if there are too many records.</span>
            </div>
          </fieldset>
        </form>
        {error && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">{error}</p>}
        {review && (
          <>
            <section className="rounded-xl border border-slate-200 bg-white p-5">
              <h2 className="font-semibold text-slate-900">{review.employee_code} - {review.employee_name}</h2>
              <p className="mt-1 text-xs text-slate-500">Company: {review.company_code}. {review.from_date} to {review.to_date}</p>
              <dl className="mt-4 grid grid-cols-2 gap-4 text-sm sm:grid-cols-4">
                {[['Recorded punches', review.recorded_count], ['Rejected attempts', review.rejected_count],
                  ['Entries to review', review.review_count], ['Missing GPS evidence', review.missing_gps_count]].map(([label, count]) => (
                  <div key={label}><dt className="text-slate-500">{label}</dt><dd className="mt-1 text-xl font-bold text-slate-900">{count}</dd></div>
                ))}
              </dl>
            </section>
            {review.entries.length === 0 ? (
              <p className="rounded-lg bg-white p-5 text-sm text-slate-600">No attributable attendance evidence was found for this company and period. Missing or ambiguous company attribution is withheld, not treated as proof of no activity.</p>
            ) : (
              <section className="rounded-xl border border-slate-200 bg-white p-5">
                <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
                  <p className="text-xs text-slate-500">Click a column heading to sort. Export includes all {review.entries.length} matching entries.</p>
                  <button disabled={loading || exporting} onClick={() => void exportCsv()} className="rounded-lg border border-indigo-300 px-4 py-2 text-sm font-semibold text-indigo-700 disabled:opacity-50">
                    {exporting ? 'Exporting...' : 'Export CSV'}
                  </button>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[1050px] text-left text-xs">
                    <thead><tr>{columns.map(([key, label]) => <SortHeader key={key} label={label} active={sortBy === key} direction={direction}
                      disabled={loading || exporting} className="border-b px-3 py-3 text-slate-500"
                      onClick={() => void loadReview(review.employee_code, review.from_date, review.to_date, key, sortBy === key && direction === 'asc' ? 'desc' : 'asc')} />)}</tr></thead>
                    <tbody>{review.entries.slice(page * pageSize, (page + 1) * pageSize).map((entry) => (
                      <tr key={entry.id} className="border-b border-slate-100 align-top">
                        <td className="px-3 py-3"><p className="font-semibold">{formatManilaDateTime(entry.punched_at)}</p><p>{entry.action.replaceAll('_', ' ')}</p>
                          {entry.corrected_at && <p className="mt-1 text-slate-500">Corrected: {formatManilaDateTime(entry.corrected_at)}</p>}
                        </td>
                        <td className="px-3 py-3"><p>{entry.outcome}</p><p className="text-slate-500">{entry.record_status}</p>
                          {entry.reason && <p className="mt-1 max-w-xs text-rose-700">{entry.rule_code}: {entry.reason}</p>}
                        </td>
                        <td className="px-3 py-3">{entry.latitude !== null && entry.longitude !== null
                          ? <><p>{entry.latitude.toFixed(6)}, {entry.longitude.toFixed(6)}</p><p className="text-slate-500">Accuracy: {entry.accuracy_meters === null ? 'Unavailable' : `${entry.accuracy_meters} m`}</p></>
                          : 'Unavailable'}</td>
                        <td className="px-3 py-3">{entry.location_name ?? 'Not recorded'}<p className="text-slate-500">{entry.client_channel ?? 'Channel not recorded'}</p></td>
                        <td className="px-3 py-3">{entry.distance_from_previous_meters === null ? '--' : <><p>{entry.distance_from_previous_meters} m from previous GPS punch</p>
                          <p className="text-slate-500">{entry.speed_from_previous_kmh === null ? 'Same timestamp; speed unavailable' : `${entry.speed_from_previous_kmh} km/h (reported points)`}</p></>}</td>
                        <td className="px-3 py-3">{entry.indicators.length === 0 ? 'No review indicators' : entry.indicators.map((indicator) => (
                          <p key={indicator.code} className={`mb-2 max-w-sm ${indicator.level === 'review' ? 'text-amber-800' : 'text-slate-600'}`}>{indicator.message}</p>
                        ))}</td>
                      </tr>
                    ))}</tbody>
                  </table>
                </div>
                <div className="mt-4 flex items-center justify-between text-sm">
                  <button disabled={page === 0} onClick={() => setPage((current) => current - 1)} className="rounded border px-3 py-1 disabled:opacity-40">Previous</button>
                  <span>Page {page + 1} of {Math.ceil(review.entries.length / pageSize)}</span>
                  <button disabled={(page + 1) * pageSize >= review.entries.length} onClick={() => setPage((current) => current + 1)} className="rounded border px-3 py-1 disabled:opacity-40">Next</button>
                </div>
              </section>
            )}
          </>
        )}
      </main>
    </div>
  )
}

import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import { LoaderCircle, Send, Trophy } from 'lucide-react'
import AttendanceDeadlines from '../components/common/AttendanceDeadlines'
import HelpLink from '../features/help/HelpLink'
import TopNav from '../components/dashboard/TopNav'
import type { NavView } from '../components/dashboard/TopNav'
import { useLogout } from '../hooks/useLogout'
import {
  cancelIncentiveApplication,
  createIncentiveApplication,
  fetchIncentiveOptions,
  fetchMyIncentiveApplications,
  type IncentiveApplication,
  type IncentiveOption,
  type IncentiveStatus,
} from '../lib/incentiveApi'
import { formatDuration, formatManilaDateTime } from '../lib/officialBusinessApi'

interface Props {
  employeeName: string
  previewOnly?: boolean
  onNavigate?: (view: NavView) => void
  onLoggedOut?: () => void
}

const inputClass = 'mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100 disabled:bg-slate-50'
const statusStyles: Record<IncentiveStatus, string> = {
  PENDING: 'bg-amber-50 text-amber-700',
  APPROVED: 'bg-emerald-50 text-emerald-700',
  REJECTED: 'bg-rose-50 text-rose-700',
  CANCELLED: 'bg-slate-100 text-slate-500',
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : 'Could not load or save early-out incentive applications.'
}

function timeOnly(value: string | null): string {
  return value
    ? new Date(value).toLocaleTimeString('en-PH', { timeZone: 'Asia/Manila', hour: 'numeric', minute: '2-digit' })
    : '--'
}

function optionLabel(option: IncentiveOption): string {
  return `${option.work_date} · ${timeOnly(option.clock_in_at)}–${timeOnly(option.clock_out_at)} · ${formatDuration(option.total_minutes)} to excuse`
}

export default function EarlyOutIncentive({ employeeName, previewOnly = false, onNavigate, onLoggedOut }: Props) {
  const { logout } = useLogout({ onLoggedOut })
  const [options, setOptions] = useState<IncentiveOption[]>([])
  const [applications, setApplications] = useState<IncentiveApplication[]>([])
  const [attendanceId, setAttendanceId] = useState('')
  const [jobOrder, setJobOrder] = useState('')
  const [remarks, setRemarks] = useState('')
  const [loading, setLoading] = useState(!previewOnly)
  const [saving, setSaving] = useState(false)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)

  const load = useCallback(async () => {
    if (previewOnly) return
    setLoading(true)
    try {
      const [nextOptions, nextApplications] = await Promise.all([fetchIncentiveOptions(), fetchMyIncentiveApplications()])
      setOptions(nextOptions)
      setApplications(nextApplications)
      setAttendanceId((current) => (nextOptions.some((option) => option.attendance_record_id === current) ? current : nextOptions[0]?.attendance_record_id ?? ''))
      setError(null)
    } catch (loadError) {
      setError(errorText(loadError))
    } finally {
      setLoading(false)
    }
  }, [previewOnly])

  useEffect(() => { void load() }, [load])

  const selected = useMemo(
    () => options.find((option) => option.attendance_record_id === attendanceId) ?? null,
    [options, attendanceId],
  )

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected) return
    setSaving(true)
    setError(null)
    setSuccess(null)
    try {
      const created = await createIncentiveApplication({
        attendance_record_id: selected.attendance_record_id,
        job_order_reference: jobOrder.trim(),
        accomplishment_remarks: remarks.trim(),
      })
      setSuccess(`${created.application_no} was submitted to your approver.`)
      setJobOrder('')
      setRemarks('')
      await load()
    } catch (saveError) {
      setError(errorText(saveError))
    } finally {
      setSaving(false)
    }
  }

  async function cancel(application: IncentiveApplication) {
    setBusyId(application.id)
    setError(null)
    setSuccess(null)
    try {
      await cancelIncentiveApplication(application.id, application.row_version)
      setSuccess(`${application.application_no} was cancelled.`)
      await load()
    } catch (cancelError) {
      setError(errorText(cancelError))
    } finally {
      setBusyId(null)
    }
  }

  const disabled = previewOnly || loading || saving

  return (
    <div className="min-h-svh bg-slate-100 pb-10">
      <TopNav employeeName={employeeName} activeView="early-out-incentive" onNavigate={onNavigate} onSignOut={logout} />
      <main className="w-full space-y-5 px-4 py-6 sm:px-6 lg:px-8">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="text-xs font-bold uppercase tracking-wide text-indigo-600">Employee self-service</p>
            <h1 className="mt-1 flex items-center gap-2 text-2xl font-extrabold text-slate-900">Early-Out Incentive <HelpLink section="2.6a" onNavigate={onNavigate} /></h1>
            <p className="mt-2 text-sm text-slate-500">
              Finished your job order early? File for the day so your late and undertime are excused once approved.
            </p>
          </div>
          <button type="button" onClick={() => onNavigate?.('dashboard')} className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700">Back to dashboard</button>
        </div>
        {previewOnly && <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">Employee preview only. Use an employee-linked account to file early-out incentives.</p>}
        {!previewOnly && <AttendanceDeadlines />}
        {error && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">{error}</p>}
        {success && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-800">{success}</p>}

        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
          <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
            <Trophy className="h-5 w-5 text-indigo-600" aria-hidden="true" />New early-out incentive
          </h2>
          <p className="mt-2 text-xs leading-5 text-slate-500">
            Choose a completed attendance day with late or undertime in your current payroll cutoff. Once your approver or HR Admin approves it, the day is credited as your full required hours.
          </p>
          {loading && <p role="status" className="mt-4 text-sm text-slate-500">Loading your attendance...</p>}
          {!loading && !previewOnly && options.length === 0 && (
            <p className="mt-4 rounded-lg bg-slate-50 px-4 py-3 text-sm text-slate-500">No completed attendance with late or undertime in your current payroll cutoff is available to file.</p>
          )}
          {options.length > 0 && (
            <form onSubmit={(event) => void submit(event)} className="mt-5">
              <fieldset disabled={disabled} className="grid gap-4 sm:grid-cols-2">
                <legend className="sr-only">Early-out incentive details</legend>
                <label className="text-xs font-semibold text-slate-700 sm:col-span-2">Attendance day
                  <select required value={attendanceId} onChange={(event) => setAttendanceId(event.target.value)} className={inputClass}>
                    {options.map((option) => <option key={option.attendance_record_id} value={option.attendance_record_id}>{optionLabel(option)}</option>)}
                  </select>
                </label>
                {selected && (
                  <div className="grid gap-2 rounded-lg border border-indigo-100 bg-indigo-50 p-3 text-xs text-indigo-800 sm:col-span-2 sm:grid-cols-4">
                    <p>Schedule<br /><span className="font-semibold">{timeOnly(selected.expected_clock_in_at)}–{timeOnly(selected.expected_clock_out_at)}</span></p>
                    <p>Actual<br /><span className="font-semibold">{timeOnly(selected.clock_in_at)}–{timeOnly(selected.clock_out_at)}</span></p>
                    <p>Late / undertime<br /><span className="font-semibold">{formatDuration(selected.late_minutes)} / {formatDuration(selected.undertime_minutes)}</span></p>
                    <p>To be excused<br /><span className="text-base font-bold">{formatDuration(selected.total_minutes)}</span></p>
                  </div>
                )}
                <label className="text-xs font-semibold text-slate-700">Job order reference
                  <input required maxLength={100} value={jobOrder} onChange={(event) => setJobOrder(event.target.value)} placeholder="e.g. JO-2026-0142" className={inputClass} />
                </label>
                <label className="text-xs font-semibold text-slate-700 sm:col-span-2">Accomplishment remarks
                  <textarea required maxLength={5000} rows={4} value={remarks} onChange={(event) => setRemarks(event.target.value)} placeholder="Describe the job order you completed." className={inputClass} />
                </label>
                <div className="flex justify-end sm:col-span-2">
                  <button type="submit" disabled={disabled || !selected || !jobOrder.trim() || !remarks.trim()} className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50">
                    {saving ? <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" /> : <Send className="h-4 w-4" aria-hidden="true" />}
                    {saving ? 'Submitting...' : 'Submit for approval'}
                  </button>
                </div>
              </fieldset>
            </form>
          )}
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
          <h2 className="text-base font-bold text-slate-900">My Early-Out Incentive Applications</h2>
          {!loading && !previewOnly && applications.length === 0 && <p className="mt-4 text-sm text-slate-500">No applications yet.</p>}
          {applications.length > 0 && <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[860px] text-left text-xs">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>{['Application', 'Date / actual time', 'Job order / remarks', 'Excused', 'Status', ''].map((heading) => <th key={heading} className="px-3 py-3">{heading}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-slate-100">{applications.map((application) => (
                <tr key={application.id} className="align-top">
                  <td className="px-3 py-3"><p className="font-semibold text-slate-800">{application.application_no}</p><p className="mt-1 text-slate-500">Filed {formatManilaDateTime(application.created_at)}</p></td>
                  <td className="px-3 py-3 text-slate-600"><p>{application.work_date}</p><p className="mt-1">{timeOnly(application.clock_in_at)}–{timeOnly(application.clock_out_at)}</p></td>
                  <td className="px-3 py-3 text-slate-600"><p className="font-semibold text-slate-800">{application.job_order_reference}</p><p className="mt-1 max-w-sm whitespace-pre-line">{application.accomplishment_remarks}</p></td>
                  <td className="px-3 py-3"><p>{formatDuration(application.total_minutes)}</p><p className="mt-1 text-slate-500">Late {formatDuration(application.late_minutes)} · UT {formatDuration(application.undertime_minutes)}</p></td>
                  <td className="px-3 py-3"><span className={`rounded-full px-2 py-1 font-semibold ${statusStyles[application.status]}`}>{application.status}</span>{application.rejection_reason && <p className="mt-2 max-w-xs whitespace-pre-line text-rose-700">Rejection reason: {application.rejection_reason}</p>}</td>
                  <td className="px-3 py-3">{application.status === 'PENDING' && <button type="button" disabled={busyId === application.id || previewOnly} onClick={() => void cancel(application)} className="rounded border border-rose-200 px-2 py-1 font-semibold text-rose-700 disabled:opacity-50">Cancel</button>}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>}
        </section>
      </main>
    </div>
  )
}

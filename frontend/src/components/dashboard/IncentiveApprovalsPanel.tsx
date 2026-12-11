import { useEffect, useState } from 'react'
import AttendanceDeadlines from '../common/AttendanceDeadlines'
import {
  decideIncentiveApplication,
  fetchPendingIncentiveApplications,
  type IncentiveApplication,
} from '../../lib/incentiveApi'
import { formatDuration } from '../../lib/officialBusinessApi'

interface Props {
  onPendingCountChange?: (count: number | null) => void
}

function timeOnly(value: string | null): string {
  return value
    ? new Date(value).toLocaleTimeString('en-PH', { timeZone: 'Asia/Manila', hour: 'numeric', minute: '2-digit' })
    : '--'
}

export default function IncentiveApprovalsPanel({ onPendingCountChange }: Props) {
  const [applications, setApplications] = useState<IncentiveApplication[]>([])
  const [reasons, setReasons] = useState<Record<string, string>>({})
  const [isLoading, setIsLoading] = useState(true)
  const [savingId, setSavingId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)

  useEffect(() => {
    let current = true
    fetchPendingIncentiveApplications()
      .then((records) => {
        if (!current) return
        setApplications(records)
        onPendingCountChange?.(records.length)
      })
      .catch((cause: unknown) => {
        if (current) {
          setError(cause instanceof Error ? cause.message : 'Could not load pending early-out incentives.')
          onPendingCountChange?.(null)
        }
      })
      .finally(() => { if (current) setIsLoading(false) })
    return () => { current = false }
  }, [onPendingCountChange])

  async function decide(application: IncentiveApplication, decision: 'APPROVED' | 'REJECTED') {
    if (savingId) return
    const rejectionReason = (reasons[application.id] ?? '').trim()
    if (decision === 'REJECTED' && !rejectionReason) {
      setError('Enter a rejection reason before rejecting.')
      return
    }
    setSavingId(application.id)
    setError(null)
    setSuccess(null)
    try {
      const result = await decideIncentiveApplication(
        application.id, decision, application.row_version, decision === 'REJECTED' ? rejectionReason : undefined,
      )
      const next = applications.filter((item) => item.id !== application.id)
      setApplications(next)
      onPendingCountChange?.(next.length)
      setSuccess(`${result.application_no} was ${result.status.toLowerCase()}.`)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save the early-out incentive decision.')
    } finally {
      setSavingId(null)
    }
  }

  return (
    <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <AttendanceDeadlines scope="team" />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-extrabold text-slate-900">Early-out incentive applications</h2>
          <p className="mt-1 text-sm text-slate-500">
            Approving excuses the day's full late and undertime, so the employee is credited the required hours.
          </p>
        </div>
        <span className="rounded-full bg-violet-50 px-3 py-1 text-xs font-semibold text-violet-700">
          {isLoading ? 'Loading...' : error ? 'Unavailable' : `${applications.length} pending`}
        </span>
      </div>

      {error && <p role="alert" className="mt-4 text-sm text-rose-700">{error}</p>}
      {success && <p role="status" className="mt-4 text-sm text-emerald-700">{success}</p>}
      {isLoading ? (
        <p className="mt-5 text-sm text-slate-500">Loading early-out incentives…</p>
      ) : error && applications.length === 0 ? null : applications.length === 0 ? (
        <p className="mt-5 rounded-lg bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">
          There are no pending early-out incentive applications.
        </p>
      ) : (
        <div className="mt-5 overflow-x-auto">
          <table className="w-full min-w-[1000px] text-left text-sm">
            <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400">
              <tr>
                <th className="px-3 py-3">Employee</th>
                <th className="px-3 py-3">Date / actual time</th>
                <th className="px-3 py-3">Job order / accomplishment</th>
                <th className="px-3 py-3">To excuse</th>
                <th className="px-3 py-3 text-right">Decision</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {applications.map((application) => {
                const isSaving = savingId === application.id
                return (
                  <tr key={application.id} className="align-top">
                    <td className="px-3 py-4">
                      <p className="font-semibold text-slate-900">{application.employee_name}</p>
                      <p className="mt-1 text-xs text-slate-500">{application.employee_code} · {application.application_no}</p>
                    </td>
                    <td className="px-3 py-4 text-xs text-slate-600">
                      <p>{application.work_date}</p>
                      <p className="mt-1">{timeOnly(application.clock_in_at)}–{timeOnly(application.clock_out_at)}</p>
                    </td>
                    <td className="px-3 py-4 text-xs text-slate-600">
                      <p className="font-semibold text-slate-800">{application.job_order_reference}</p>
                      <p className="mt-1 max-w-sm whitespace-pre-line">{application.accomplishment_remarks}</p>
                    </td>
                    <td className="px-3 py-4 text-xs text-slate-600">
                      <p className="text-sm font-bold text-slate-900">{formatDuration(application.total_minutes)}</p>
                      <p className="mt-1">Late {formatDuration(application.late_minutes)} · UT {formatDuration(application.undertime_minutes)}</p>
                    </td>
                    <td className="px-3 py-4 text-right">
                      <label className="mb-2 block text-left text-xs text-slate-700">Rejection reason (required to reject)
                        <textarea maxLength={2000} value={reasons[application.id] ?? ''} disabled={isSaving}
                          onChange={(event) => setReasons((current) => ({ ...current, [application.id]: event.target.value }))}
                          className="mt-1 block w-full rounded border border-slate-300 px-2 py-1.5" />
                      </label>
                      <div className="flex justify-end gap-2">
                        <button
                          type="button"
                          disabled={isSaving}
                          onClick={() => void decide(application, 'APPROVED')}
                          className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          Approve
                        </button>
                        <button
                          type="button"
                          disabled={isSaving || !(reasons[application.id] ?? '').trim()}
                          onClick={() => void decide(application, 'REJECTED')}
                          className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-sm font-semibold text-rose-700 shadow-sm hover:bg-rose-100 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          Reject
                        </button>
                      </div>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

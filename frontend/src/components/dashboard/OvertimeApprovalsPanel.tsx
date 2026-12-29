import { useState } from 'react'
import AttendanceDeadlines from '../common/AttendanceDeadlines'
import type { OvertimeApplication } from '../../lib/attendanceApi'

interface Props {
  requests: OvertimeApplication[]
  isLoading: boolean
  error: string | null
  savingId: string | null
  onDecision: (
    applicationId: string,
    decision: 'APPROVED' | 'REJECTED',
    approvedMinutes: number,
    rejectionReason?: string,
    waiveBreak?: boolean,
    breakWaiverReason?: string,
    expectedBreakMinutes?: number,
  ) => Promise<void>
}

function formatMinutes(minutes: number): string {
  return `${Math.floor(minutes / 60)}h ${minutes % 60}m`
}

function overtimeTypeLabel(type: OvertimeApplication['overtime_type']): string {
  switch (type) {
    case 'REGULAR_OVERTIME':
      return 'Regular OT'
    case 'NIGHT_DIFFERENTIAL_OVERTIME':
      return 'Night OT'
    case 'NIGHT_DIFFERENTIAL':
      return 'Night differential'
    case 'REST_DAY_WORK':
      return 'Rest-day work'
  }
}

export default function OvertimeApprovalsPanel({
  requests,
  isLoading,
  error,
  savingId,
  onDecision,
}: Props) {
  const [drafts, setDrafts] = useState<Record<string, number>>({})
  const [reasons, setReasons] = useState<Record<string, string>>({})
  const [waivers, setWaivers] = useState<Record<string, boolean>>({})
  const [waiverReasons, setWaiverReasons] = useState<Record<string, string>>({})

  function getDraft(request: OvertimeApplication): number {
    return drafts[request.id] ?? Math.floor(request.requested_minutes / 15) * 15
  }

  return (
    <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <AttendanceDeadlines scope="team" />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-extrabold text-slate-900">Overtime and rest-day applications</h2>
          <p className="mt-1 text-sm text-slate-500">
            Approve in 15-minute increments. A qualifying unpaid break is deducted unless waived with a reason.
          </p>
        </div>
        <span className="rounded-full bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-700">
          {isLoading ? 'Loading...' : error ? 'Unavailable' : `${requests.length} pending`}
        </span>
      </div>

      {error && <p role="alert" className="mt-4 text-sm text-rose-700">{error}</p>}
      {isLoading ? (
        <p className="mt-5 text-sm text-slate-500">Loading overtime applications…</p>
      ) : error && requests.length === 0 ? null : requests.length === 0 ? (
        <p className="mt-5 rounded-lg bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">
          There are no pending overtime applications.
        </p>
      ) : (
        <div className="mt-5 overflow-x-auto">
          <table className="w-full min-w-[1050px] text-left text-sm">
            <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400">
              <tr>
                <th className="px-3 py-3">Employee / date</th>
                <th className="px-3 py-3">Application</th>
                <th className="px-3 py-3">Requested</th>
                <th className="px-3 py-3">Approve hours</th>
                <th className="px-3 py-3 text-right">Decision</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {requests.map((request) => {
                const isSaving = savingId === request.id
                return (
                  <tr key={request.id} className="align-top">
                    <td className="px-3 py-4">
                      <p className="font-semibold text-slate-900">{request.employee_name}</p>
                      <p className="mt-1 text-xs text-slate-500">
                        {request.employee_code} · {request.attendance_date}
                      </p>
                    </td>
                    <td className="px-3 py-4">
                      <p className="font-semibold text-slate-700">{overtimeTypeLabel(request.overtime_type)}</p>
                      <p className="mt-1 text-xs text-slate-500">{request.application_no}</p>
                      {request.official_business_request_id && <p className="mt-1 text-xs font-medium text-indigo-700">Generated from approved official business</p>}
                      <p className="mt-1 max-w-sm text-xs text-slate-600">{request.reason}</p>
                    </td>
                    <td className="px-3 py-4 text-xs text-slate-600">
                      <p>{formatMinutes(request.requested_minutes)} requested</p>
                      <p>{formatMinutes(request.potential_ot_minutes)} calculated</p>
                      {request.overtime_type === 'REST_DAY_WORK' && <p>Approved time starts at clock-in; first 8 hours are rest-day work, then overtime.</p>}
                    </td>
                    <td className="px-3 py-4">
                      <label className="text-xs text-slate-500">
                        Approved (hours)
                        <select
                          value={getDraft(request)}
                          disabled={isSaving}
                          onChange={(event) => {
                            setDrafts((current) => ({
                              ...current,
                              [request.id]: Number(event.target.value),
                            }))
                          }}
                          className="mt-1 block w-32 rounded border border-slate-300 px-2 py-1.5 text-xs text-slate-700 disabled:opacity-50"
                        >
                          {Array.from({ length: Math.floor(request.requested_minutes / 15) + 1 }, (_, index) =>
                            <option key={index} value={index * 15}>{(index / 4).toFixed(2)}</option>,
                          )}
                        </select>
                      </label>
                      {request.break_preview ? <>
                        <p className="mt-1 text-xs text-slate-600">
                          Break: {formatMinutes(request.break_preview.deduction_minutes)}
                          {request.break_preview.already_deducted ? ' (already deducted)' : ''}
                          {request.break_preview.schedule_date ? ` · schedule ${request.break_preview.schedule_date}` : ''}
                          {request.break_preview.fallback_used ? ' · default one hour' : ''}
                        </p>
                        <p className="mt-1 text-xs font-semibold text-slate-700">
                          Payable: {formatMinutes(Math.floor(Math.max(0, getDraft(request) - (waivers[request.id] ? 0 : request.break_preview.deduction_minutes)) / 15) * 15)}
                        </p>
                        {request.break_preview.deduction_minutes > 0 && <>
                          <label className="mt-2 flex gap-1 text-xs">
                            <input type="checkbox" checked={waivers[request.id] ?? false} disabled={isSaving}
                              onChange={(event) => setWaivers((current) => ({ ...current, [request.id]: event.target.checked }))} />
                            Waive automatic break
                          </label>
                          {waivers[request.id] && <label className="mt-1 block text-xs">Waiver reason (required)
                            <textarea maxLength={2000} value={waiverReasons[request.id] ?? ''} disabled={isSaving}
                              onChange={(event) => setWaiverReasons((current) => ({ ...current, [request.id]: event.target.value }))}
                              className="mt-1 block w-full rounded border border-slate-300 px-2 py-1.5" />
                          </label>}
                        </>}
                      </> : <p role="alert" className="mt-1 text-xs text-rose-700">Break calculation unavailable. Refresh before approving.</p>}
                    </td>
                    <td className="px-3 py-4 text-right">
                      <label className="mb-2 block text-left text-xs text-slate-700">Rejection reason (required to reject)
                        <textarea maxLength={2000} value={reasons[request.id] ?? ''} disabled={isSaving}
                          onChange={(event) => setReasons((current) => ({ ...current, [request.id]: event.target.value }))}
                          className="mt-1 block w-full rounded border border-slate-300 px-2 py-1.5" />
                      </label>
                      <div className="flex justify-end gap-2">
                        <button
                          type="button"
                          disabled={isSaving || !request.break_preview || (waivers[request.id] && !(waiverReasons[request.id] ?? '').trim()) || getDraft(request) - (waivers[request.id] ? 0 : (request.break_preview?.deduction_minutes ?? 0)) < 15}
                          onClick={() => void onDecision(request.id, 'APPROVED', getDraft(request), undefined, waivers[request.id] ?? false, waiverReasons[request.id]?.trim(), request.break_preview?.deduction_minutes)}
                          className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-emerald-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          Approve amount
                        </button>
                        <button
                          type="button"
                          disabled={isSaving || !(reasons[request.id] ?? '').trim()}
                          onClick={() => void onDecision(request.id, 'REJECTED', 0, reasons[request.id].trim())}
                          className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-sm font-semibold text-rose-700 shadow-sm transition hover:bg-rose-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-500 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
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

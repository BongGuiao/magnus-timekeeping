import { useEffect, useRef, useState } from 'react'
import { apiClient } from '../../lib/apiClient'
import { getAttendanceErrorMessage } from '../../lib/attendanceApi'
import type { ApiSuccessEnvelope } from '../../types/auth'

interface ReturnToWorkNotice {
  id: string
  employee_no: string
  employee_name: string
  issued_at: string
  read_at: string | null
  received_at: string | null
  work_date: string | null
  clock_in_at: string | null
  clock_out_at: string | null
}

function formatDateTime(value: string): string {
  return new Date(value).toLocaleString('en-PH', {
    timeZone: 'Asia/Manila', year: 'numeric', month: 'short', day: 'numeric',
    hour: 'numeric', minute: '2-digit',
  })
}

export default function ReturnToWorkNotices({ onClose }: { onClose: () => void }) {
  const [notices, setNotices] = useState<ReturnToWorkNotice[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('all')
  const request = useRef(0)

  async function refresh() {
    const current = ++request.current
    setLoading(true)
    try {
      const response = await apiClient.get<ApiSuccessEnvelope<ReturnToWorkNotice[]>>('/attendance/notices/return-to-work-monitoring')
      if (current === request.current) {
        setNotices(response.data.data)
        setError(null)
      }
    } catch (reason) {
      if (current === request.current) setError(getAttendanceErrorMessage(reason, 'Could not load return-to-work notices.'))
    } finally {
      if (current === request.current) setLoading(false)
    }
  }

  useEffect(() => {
    void refresh()
    return () => { request.current++ }
  }, [])

  const query = search.trim().toLowerCase()
  const visible = notices.filter((notice) => (
    `${notice.employee_name} ${notice.employee_no}`.toLowerCase().includes(query)
    && (status === 'all' || (status === 'acknowledged' ? notice.received_at !== null : notice.received_at === null))
  ))

  return (
    <section id="return-to-work-notices" aria-label="Return-to-work notices" className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-extrabold text-slate-900">Return-to-work notices</h2>
          <p className="mt-1 text-sm text-slate-500">Receipt and first clock-in after acknowledgement. All times are Philippine time.</p>
        </div>
        <div className="flex gap-2">
          <button type="button" onClick={() => void refresh()} disabled={loading} className="rounded-lg border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-600 disabled:opacity-50">Refresh</button>
          <button type="button" onClick={onClose} className="rounded-lg border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-600">Close</button>
        </div>
      </div>
      <div className="mt-5 flex flex-wrap gap-3">
        <label className="text-sm text-slate-600">Employee
          <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Name or employee number" className="ml-2 rounded-lg border border-slate-300 px-3 py-2 text-slate-900" />
        </label>
        <label className="text-sm text-slate-600">Receipt
          <select value={status} onChange={(event) => setStatus(event.target.value)} className="ml-2 rounded-lg border border-slate-300 px-3 py-2 text-slate-900">
            <option value="all">All notices</option>
            <option value="acknowledged">Acknowledged</option>
            <option value="pending">Not acknowledged</option>
          </select>
        </label>
      </div>
      {error && <p role="alert" className="mt-4 text-sm text-red-700">{error} <button type="button" className="underline" onClick={() => void refresh()}>Retry</button></p>}
      {loading ? <p className="mt-5 text-sm text-slate-500">Loading notices…</p> : !error && visible.length === 0 ? (
        <p className="mt-5 rounded-lg bg-slate-50 px-4 py-6 text-sm text-slate-500">No matching return-to-work notices.</p>
      ) : !error && (
        <div className="mt-5 overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-sm">
            <thead className="border-b border-slate-200 text-xs uppercase text-slate-400">
              <tr><th className="px-3 py-3">Employee</th><th className="px-3 py-3">Notice issued</th><th className="px-3 py-3">Acknowledgement</th><th className="px-3 py-3">First clock-in after receipt</th><th className="px-3 py-3">Clock-out</th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {visible.map((notice) => (
                <tr key={notice.id}>
                  <td className="px-3 py-3"><p className="font-semibold text-slate-800">{notice.employee_name}</p><p className="text-xs text-slate-500">{notice.employee_no}</p></td>
                  <td className="px-3 py-3 text-slate-600">{formatDateTime(notice.issued_at)}</td>
                  <td className="px-3 py-3">
                    {notice.received_at ? <><span className="font-semibold text-emerald-700">Acknowledged</span><p className="text-slate-600">{formatDateTime(notice.received_at)}</p></> : <span className="font-semibold text-amber-700">{notice.read_at ? 'Read, not acknowledged' : 'Not acknowledged'}</span>}
                  </td>
                  <td className="px-3 py-3 text-slate-600">{!notice.received_at ? 'Awaiting acknowledgement' : notice.clock_in_at ? <>{formatDateTime(notice.clock_in_at)}<p className="text-xs text-slate-500">Work date: {notice.work_date}</p></> : 'No clock-in recorded yet'}</td>
                  <td className="px-3 py-3 text-slate-600">{!notice.clock_in_at ? '—' : notice.clock_out_at ? formatDateTime(notice.clock_out_at) : 'No clock-out recorded'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

import { useState, type FormEvent } from 'react'
import { fetchOfflineAudit, type OfflineAuditEvent, type OfflineAuditScope, type OfflineAuditState } from '../../lib/offlineAttendanceApi'
import { formatManilaDateTime } from '../../lib/officialBusinessApi'

const manilaDate = (daysAgo = 0) => new Date(Date.now() + 8 * 60 * 60 * 1000 - daysAgo * 86_400_000).toISOString().slice(0, 10)
const fieldClass = 'mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm'

function statusLabel(item: OfflineAuditEvent): string {
  if (item.status === 'NEEDS_REVIEW') return item.reviewed_at ? 'Needs review - closed without applying' : 'Needs review - pending'
  if (item.status === 'REJECTED') return item.reviewed_at ? 'Disapproved' : 'Rejected by system'
  return item.reviewed_at ? 'Approved' : 'Accepted automatically'
}

export default function OfflineAttendanceAuditPanel({ scope }: { scope: OfflineAuditScope }) {
  const [fromDate, setFromDate] = useState(() => manilaDate(6))
  const [toDate, setToDate] = useState(() => manilaDate())
  const [employeeCode, setEmployeeCode] = useState('')
  const [state, setState] = useState<OfflineAuditState>('pending')
  const [items, setItems] = useState<OfflineAuditEvent[] | null>(null)
  const [offset, setOffset] = useState(0)
  const [nextOffset, setNextOffset] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function load(next: number) {
    setBusy(true)
    setError('')
    try {
      const result = await fetchOfflineAudit(scope, fromDate, toDate, state, employeeCode, next)
      setItems(result.items)
      setOffset(next)
      setNextOffset(result.next_offset)
    } catch (cause) {
      setItems(null)
      setError(cause instanceof Error ? cause.message : 'Could not load offline attendance audit.')
    } finally {
      setBusy(false)
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!busy) void load(0)
  }

  return (
    <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-6">
      <h2 className="text-lg font-extrabold text-slate-900">Offline attendance audit</h2>
      <p className="mt-2 text-sm text-slate-500">Read-only history by captured date, including reviews closed without applying attendance. Times are Philippine time. Results follow your authorized scope; missing or ambiguous company attribution is withheld from auditors. GPS coordinates are reported by the phone, not proof of physical presence.</p>
      <form onSubmit={submit} className="mt-4">
        <fieldset disabled={busy} className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="text-xs font-semibold text-slate-700">From date
            <input required type="date" value={fromDate} className={fieldClass} onChange={(event) => { setFromDate(event.target.value); setItems(null) }} />
          </label>
          <label className="text-xs font-semibold text-slate-700">To date
            <input required type="date" value={toDate} className={fieldClass} onChange={(event) => { setToDate(event.target.value); setItems(null) }} />
          </label>
          <label className="text-xs font-semibold text-slate-700">Employee code (optional)
            <input maxLength={30} value={employeeCode} className={fieldClass} onChange={(event) => { setEmployeeCode(event.target.value); setItems(null) }} />
          </label>
          <label className="text-xs font-semibold text-slate-700">Status
            <select value={state} className={fieldClass} onChange={(event) => { setState(event.target.value as OfflineAuditState); setItems(null) }}>
              <option value="pending">Needs review - pending</option>
              <option value="closed">Needs review - closed without applying</option>
              <option value="accepted">Approved / accepted</option>
              <option value="rejected">Disapproved / rejected</option>
              <option value="all">All statuses</option>
            </select>
          </label>
          <div className="sm:col-span-2 lg:col-span-4">
            <button type="submit" className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">{busy ? 'Loading...' : 'View audit'}</button>
            <span className="ml-3 text-xs text-slate-500">Up to 90 days per search.</span>
          </div>
        </fieldset>
      </form>
      {error && <p role="alert" className="mt-4 text-sm text-rose-700">{error}</p>}
      {items && items.length === 0 && <p className="mt-4 text-sm text-slate-500">No matching events are visible in your authorized scope.</p>}
      {items && items.length > 0 && (
        <>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[1200px] text-left text-xs">
              <thead><tr>{['Employee / action', 'Captured / received', 'GPS / authorized geofences', 'Status / reason', 'Review', 'Attendance'].map((heading) => <th key={heading} className="border-b px-3 py-2">{heading}</th>)}</tr></thead>
              <tbody>{items.map((item) => (
                <tr key={item.event_id} className="border-b border-slate-100 align-top">
                  <td className="px-3 py-3"><p className="font-semibold">{item.employee_code ?? 'Unavailable'}</p><p>{item.action?.replaceAll('_', ' ') ?? 'Unavailable'}</p><p className="break-all text-slate-500">{item.event_id}</p></td>
                  <td className="px-3 py-3"><p>Captured: {formatManilaDateTime(item.captured_at)}</p><p>Received: {formatManilaDateTime(item.received_at)}</p></td>
                  <td className="px-3 py-3">
                    {item.location.latitude !== null && item.location.longitude !== null
                      ? <p>GPS: {item.location.latitude.toFixed(6)}, {item.location.longitude.toFixed(6)}</p>
                      : <p>GPS unavailable</p>}
                    <p>Accuracy: {item.location.accuracy_meters === null ? 'Unavailable' : `${item.location.accuracy_meters} m`}</p>
                    <p className="mt-2 font-semibold">Authorized geofences at preparation</p>
                    {item.location.geofences.length === 0 ? <p>Unavailable</p> : item.location.geofences.map((fence, index) => (
                      <div key={index} className="mt-2">
                        <p>{fence.name ?? 'Unnamed geofence'}{fence.location_type ? ` (${fence.location_type})` : ''}</p>
                        {fence.shape === 'CIRCLE' ? <>
                          <p>Radius: {fence.radius_meters === null ? 'Unavailable' : `${fence.radius_meters} m`}</p>
                          <p>Distance from center: {fence.distance_meters === null ? 'Unavailable' : `${fence.distance_meters} m`}</p>
                          {fence.fits_snapshot !== null && <p>{fence.fits_snapshot ? 'GPS reading fits saved circle' : 'GPS reading does not fit saved circle'}</p>}
                        </> : <p>Radius and center distance are unavailable for {fence.shape === 'POLYGON' ? 'polygon geofences' : 'this geofence'}.</p>}
                      </div>
                    ))}
                  </td>
                  <td className="px-3 py-3"><p className="font-semibold">{statusLabel(item)}</p>
                    {item.reason && <p className="mt-1 max-w-xs text-amber-800">{item.reason}</p>}
                    {item.clock_trusted === false && <p className="mt-1 text-amber-800">Clock reference untrusted</p>}
                  </td>
                  <td className="px-3 py-3">{item.reviewed_at ? <><p>{formatManilaDateTime(item.reviewed_at)}</p><p>Reviewer: {item.reviewer_code ?? 'Unavailable'}</p>{item.review_notes && <p className="mt-1 max-w-xs">{item.review_notes}</p>}</> : 'Not reviewed'}</td>
                  <td className="break-all px-3 py-3">{item.attendance_id ?? 'Not applied'}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
          <div className="mt-4 flex items-center justify-between text-sm">
            <button type="button" disabled={busy || offset === 0} onClick={() => void load(Math.max(0, offset - 50))} className="rounded border px-3 py-1 disabled:opacity-40">Previous</button>
            <span>Page {Math.floor(offset / 50) + 1}</span>
            <button type="button" disabled={busy || nextOffset === null} onClick={() => { if (nextOffset !== null) void load(nextOffset) }} className="rounded border px-3 py-1 disabled:opacity-40">Next</button>
          </div>
        </>
      )}
    </section>
  )
}

import { useState } from 'react'
import { approveOfflineEvent, disapproveOfflineEvent, fetchOfflineReviewAttendance, fetchOfflineReviewEvents, type OfflineReviewAttendance, type OfflineReviewEvent } from '../../lib/offlineAttendanceApi'
import { apiClient } from '../../lib/apiClient'

type AttendanceView = { open: boolean; loading: boolean; data?: OfflineReviewAttendance; error?: string }

function formatPunch(value: string | null, corrected = false) {
  return value ? `${new Date(value).toLocaleString('en-PH', { timeZone: 'Asia/Manila' })}${corrected ? ' (corrected)' : ''}` : '—'
}

export default function OfflineAttendanceReviewPanel() {
  const [events, setEvents] = useState<OfflineReviewEvent[]>([])
  const [opened, setOpened] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notes, setNotes] = useState<Record<string, string>>({})
  const [confirmed, setConfirmed] = useState<Record<string, boolean>>({})
  const [success, setSuccess] = useState<string | null>(null)
  const [employeeCode, setEmployeeCode] = useState('')
  const [attendance, setAttendance] = useState<Record<string, AttendanceView>>({})

  async function load() {
    setOpened(true)
    setBusy(true)
    setError(null)
    setSuccess(null)
    try {
      setEvents(await fetchOfflineReviewEvents(employeeCode))
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : 'Could not load offline attendance review.')
    } finally {
      setBusy(false)
    }
  }

  async function finish(eventId: string, apply = false) {
    setSuccess(null)
    if (!notes[eventId]?.trim()) {
      setError('Enter review notes before approving or disapproving the event.')
      return
    }
    if (!confirmed[eventId]) {
      setError('Verify the employee, action and original captured time, then select the confirmation checkbox.')
      return
    }
    setBusy(true)
    setError(null)
    try {
      if (apply) await approveOfflineEvent(eventId, notes[eventId].trim())
      else await disapproveOfflineEvent(eventId, notes[eventId].trim())
      setEvents((current) => current.filter((event) => event.event_id !== eventId))
      setSuccess(apply
        ? 'Offline punch approved and applied to attendance. Refresh Attendance In and Out to see it.'
        : 'Offline punch disapproved. No attendance punch was applied.')
    } catch (reviewError) {
      setError(reviewError instanceof Error ? reviewError.message : 'Could not save this review.')
    } finally {
      setBusy(false)
    }
  }

  async function viewPhoto(eventId: string) {
    setError(null)
    try {
      const response = await apiClient.get<Blob>(`/attendance/offline/events/${eventId}/photo`, { responseType: 'blob' })
      const url = URL.createObjectURL(response.data)
      const link = document.createElement('a')
      link.href = url
      link.download = `offline-review-${eventId}.jpg`
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (photoError) {
      setError(photoError instanceof Error ? photoError.message : 'Could not load the review photo.')
    }
  }

  async function viewAttendance(eventId: string) {
    if (attendance[eventId]?.open) {
      setAttendance((current) => ({ ...current, [eventId]: { ...current[eventId], open: false } }))
      return
    }
    setAttendance((current) => ({ ...current, [eventId]: { open: true, loading: true } }))
    try {
      const data = await fetchOfflineReviewAttendance(eventId)
      setAttendance((current) => ({ ...current, [eventId]: { open: true, loading: false, data } }))
    } catch (loadError) {
      setAttendance((current) => ({ ...current, [eventId]: {
        open: true, loading: false,
        error: loadError instanceof Error ? loadError.message : 'Could not load attendance.',
      } }))
    }
  }

  return (
    <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-lg font-extrabold text-slate-900">Offline attendance review</h2>
        <button type="button" disabled={busy} onClick={() => void load()} className="rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2 text-sm font-semibold text-indigo-700 shadow-sm transition hover:bg-indigo-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50">
          {busy ? 'Loading...' : opened ? 'Search / refresh' : 'Load pending events'}
        </button>
      </div>
      <label className="mt-4 block text-sm font-medium text-slate-700">
        Search by employee code
        <input type="search" value={employeeCode} disabled={busy} placeholder="Enter employee code"
          onChange={(change) => setEmployeeCode(change.target.value)}
          onKeyDown={(key) => { if (key.key === 'Enter') void load() }}
          className="mt-1 block w-full max-w-sm rounded-lg border border-slate-300 px-3 py-2" />
      </label>
      <p className="mt-2 text-sm text-slate-500">An HR Admin or the employee's current org-unit approver can review another employee's offline punch. Results are sorted by employee code, then punch date and time, oldest first. Verify the photo and captured time, enter notes and confirm verification, then choose Approve or Disapprove. Approval applies the punch to valid attendance; disapproval does not apply it. Approval rechecks face, location, schedule, punch sequence and payroll eligibility; only a lost phone clock reference can be overridden. Resolve blocked events through HR corrections. Both decisions remove the retained photo and cannot be undone here.</p>
      {error && <p role="alert" className="mt-3 text-sm text-rose-700">{error}</p>}
      {success && <p role="status" className="mt-3 text-sm text-emerald-700">{success}</p>}
      {opened && !busy && !error && events.length === 0 && <p className="mt-3 text-sm text-slate-500">No pending offline review events.</p>}
      {events.map((event) => {
        const attendanceView = attendance[event.event_id]
        const attendanceData = attendanceView?.data
        return (
        <article key={event.event_id} className="mt-4 rounded-xl border border-slate-200 p-4">
          <h3 className="font-bold text-slate-800">{event.action.replaceAll('_', ' ')}</h3>
          <p className="mt-1 text-sm font-semibold text-slate-700">Employee code: {event.employee_code ?? 'Unavailable'}</p>
          <button type="button" disabled={attendanceView?.loading}
            aria-expanded={attendanceView?.open ?? false}
            onClick={() => void viewAttendance(event.event_id)}
            className="mt-1 text-sm font-bold text-sky-700 disabled:opacity-50">
            {attendanceView?.loading ? 'Loading attendance...' : attendanceView?.open ? 'Hide attendance' : 'View attendance'}
          </button>
          {attendanceView?.open && (
            <div className="mt-2 rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
              {attendanceView.loading && <p role="status">Loading attendance...</p>}
              {attendanceView.error && <p role="alert">{attendanceView.error}</p>}
              {attendanceData && <>
                <p className="font-semibold">Attendance from {attendanceData.from_date} to {attendanceData.to_date} (Philippine time)</p>
                {attendanceData.records.length === 0 && <p className="mt-2">No attendance records for this period.</p>}
                {attendanceData.records.map((record) => (
                  <div key={record.id} className="mt-3 border-t border-slate-200 pt-2">
                    <p className="font-semibold">{record.work_date} | {record.record_status}{record.is_absent ? ' | Absent' : ''}</p>
                    <p>Clock in: {formatPunch(record.clock_in_at, record.clock_in_corrected)} | Clock out: {formatPunch(record.clock_out_at, record.clock_out_corrected)}</p>
                    <p>First break: {formatPunch(record.first_break_out_at)} – {formatPunch(record.first_break_in_at)}</p>
                    <p>Meal break: {formatPunch(record.meal_break_out_at)} – {formatPunch(record.meal_break_in_at)}</p>
                    <p>Second break: {formatPunch(record.second_break_out_at)} – {formatPunch(record.second_break_in_at)}</p>
                    <p>OT break: {formatPunch(record.ot_break_out_at)} – {formatPunch(record.ot_break_in_at)}</p>
                  </div>
                ))}
              </>}
            </div>
          )}
          <p className="mt-1 text-xs font-medium text-slate-500">Offline queue sequence: {event.sequence}</p>
          <p className="mt-1 break-all text-xs text-slate-500">Employee user ID: {event.user_id} | Device: {event.payload.device_uuid}</p>
          <p className="mt-1 text-sm text-slate-600">Captured (Philippine time): {new Date(event.captured_at).toLocaleString('en-PH', { timeZone: 'Asia/Manila' })} | Received: {new Date(event.received_at).toLocaleString('en-PH', { timeZone: 'Asia/Manila' })}</p>
          <p className="mt-1 text-sm text-slate-600">GPS: {event.payload.latitude}, {event.payload.longitude} | Accuracy: {event.payload.accuracy} m</p>
          <p className="mt-2 text-sm text-amber-700">{event.reason}</p>
          {!event.clock_trusted && <p className="mt-1 text-sm text-amber-700">The phone's clock reference was untrusted. Approval explicitly confirms the original captured time.</p>}
          <button type="button" onClick={() => void viewPhoto(event.event_id)} className="mt-2 text-sm font-bold text-sky-700">Download review photo</button>
          <label className="mt-3 block text-sm font-medium text-slate-700">
            Review notes / disapproval reason
            <textarea maxLength={2000} value={notes[event.event_id] ?? ''} disabled={busy}
              onChange={(change) => setNotes((current) => ({ ...current, [event.event_id]: change.target.value }))}
              className="mt-1 block w-full rounded-lg border border-slate-300 p-2" />
          </label>
          <label className="mt-3 flex items-start gap-2 text-sm text-slate-700">
            <input type="checkbox" checked={confirmed[event.event_id] ?? false} disabled={busy}
              onChange={(change) => setConfirmed((current) => ({ ...current, [event.event_id]: change.target.checked }))} />
            I verified the employee, photo, action and original captured time.
          </label>
          <button type="button" disabled={busy || !confirmed[event.event_id] || !notes[event.event_id]?.trim()}
            onClick={() => void finish(event.event_id, true)}
            className="mr-3 mt-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-emerald-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50">Approve and apply to attendance</button>
          <button type="button" disabled={busy || !confirmed[event.event_id] || !notes[event.event_id]?.trim()} onClick={() => void finish(event.event_id)}
            className="mt-2 rounded-lg border border-rose-700 px-4 py-2 text-sm font-semibold text-rose-800 transition hover:bg-rose-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-600 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50">Disapprove - do not apply</button>
        </article>
      )})}
      {events.length === 50 && <p className="mt-3 text-sm text-slate-500">Showing the earliest 50 events. Review these and refresh to load the next events.</p>}
    </section>
  )
}

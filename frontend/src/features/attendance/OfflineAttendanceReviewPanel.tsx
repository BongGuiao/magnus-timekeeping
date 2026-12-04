import { useState } from 'react'
import { approveOfflineEvent, fetchOfflineReviewEvents, reviewOfflineEvent, type OfflineReviewEvent } from '../../lib/offlineAttendanceApi'
import { apiClient } from '../../lib/apiClient'

export default function OfflineAttendanceReviewPanel() {
  const [events, setEvents] = useState<OfflineReviewEvent[]>([])
  const [opened, setOpened] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notes, setNotes] = useState<Record<string, string>>({})
  const [confirmed, setConfirmed] = useState<Record<string, boolean>>({})
  const [success, setSuccess] = useState<string | null>(null)

  async function load() {
    setOpened(true)
    setBusy(true)
    setError(null)
    setSuccess(null)
    try {
      setEvents(await fetchOfflineReviewEvents())
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : 'Could not load offline attendance review.')
    } finally {
      setBusy(false)
    }
  }

  async function finish(eventId: string, apply = false) {
    setSuccess(null)
    if (!notes[eventId]?.trim()) {
      setError('Enter review notes before approving or marking an event reviewed.')
      return
    }
    if (apply && !confirmed[eventId]) {
      setError('Verify the employee, action and original captured time, then select the confirmation checkbox.')
      return
    }
    setBusy(true)
    setError(null)
    try {
      if (apply) await approveOfflineEvent(eventId, notes[eventId].trim())
      else await reviewOfflineEvent(eventId, notes[eventId].trim())
      setEvents((current) => current.filter((event) => event.event_id !== eventId))
      setSuccess(apply
        ? 'Offline punch approved and applied to attendance. Refresh Attendance In and Out to see it.'
        : 'Event marked reviewed. No attendance punch was applied.')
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

  return (
    <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-lg font-extrabold text-slate-900">Offline attendance review</h2>
        <button type="button" disabled={busy} onClick={() => void load()} className="rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2 text-sm font-semibold text-indigo-700 shadow-sm transition hover:bg-indigo-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50">
          {busy ? 'Loading...' : opened ? 'Refresh' : 'Load pending events'}
        </button>
      </div>
      <p className="mt-2 text-sm text-slate-500">HR Admins and the employee's current org-unit approver can approve another employee's offline punch. Verify the photo and original captured time first. Approval rechecks face, location, schedule, punch sequence and payroll eligibility; only a lost phone clock reference can be overridden. Resolve blocked events through HR corrections. Marking reviewed does not apply a punch. Both actions remove the retained face photo on success.</p>
      {error && <p role="alert" className="mt-3 text-sm text-rose-700">{error}</p>}
      {success && <p role="status" className="mt-3 text-sm text-emerald-700">{success}</p>}
      {opened && !busy && !error && events.length === 0 && <p className="mt-3 text-sm text-slate-500">No pending offline review events.</p>}
      {events.map((event) => (
        <article key={event.event_id} className="mt-4 rounded-xl border border-slate-200 p-4">
          <h3 className="font-bold text-slate-800">{event.action.replaceAll('_', ' ')}</h3>
          <p className="mt-1 text-sm font-semibold text-slate-700">Employee code: {event.employee_code ?? 'Unavailable'}</p>
          <p className="mt-1 break-all text-xs text-slate-500">Employee user ID: {event.user_id} | Device: {event.payload.device_uuid}</p>
          <p className="mt-1 text-sm text-slate-600">Captured (Philippine time): {new Date(event.captured_at).toLocaleString('en-PH', { timeZone: 'Asia/Manila' })} | Received: {new Date(event.received_at).toLocaleString('en-PH', { timeZone: 'Asia/Manila' })}</p>
          <p className="mt-1 text-sm text-slate-600">GPS: {event.payload.latitude}, {event.payload.longitude} | Accuracy: {event.payload.accuracy} m</p>
          <p className="mt-2 text-sm text-amber-700">{event.reason}</p>
          {!event.clock_trusted && <p className="mt-1 text-sm text-amber-700">The phone's clock reference was untrusted. Approval explicitly confirms the original captured time.</p>}
          <button type="button" onClick={() => void viewPhoto(event.event_id)} className="mt-2 text-sm font-bold text-sky-700">Download review photo</button>
          <label className="mt-3 block text-sm font-medium text-slate-700">
            Review notes / HR correction reference
            <textarea maxLength={2000} value={notes[event.event_id] ?? ''} disabled={busy}
              onChange={(change) => setNotes((current) => ({ ...current, [event.event_id]: change.target.value }))}
              className="mt-1 block w-full rounded-lg border border-slate-300 p-2" />
          </label>
          <label className="mt-3 flex items-start gap-2 text-sm text-slate-700">
            <input type="checkbox" checked={confirmed[event.event_id] ?? false} disabled={busy}
              onChange={(change) => setConfirmed((current) => ({ ...current, [event.event_id]: change.target.checked }))} />
            I verified the employee, photo, action and original captured time and authorize applying this punch to attendance.
          </label>
          <button type="button" disabled={busy || !confirmed[event.event_id] || !notes[event.event_id]?.trim()}
            onClick={() => void finish(event.event_id, true)}
            className="mr-3 mt-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-emerald-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50">Approve and apply offline punch</button>
          <button type="button" disabled={busy} onClick={() => void finish(event.event_id)}
            className="mt-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50">Mark reviewed (no payroll changes)</button>
        </article>
      ))}
      {events.length === 50 && <p className="mt-3 text-sm text-slate-500">Showing the first 50 events. Review these and refresh to load the next events.</p>}
    </section>
  )
}

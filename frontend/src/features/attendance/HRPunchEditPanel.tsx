import { useState, type FormEvent } from 'react'
import { fetchAttendanceDetailReport, type AttendanceDetailReportRecord } from '../../lib/attendanceReportApi'
import { editAttendancePunches } from '../../lib/attendanceCorrectionApi'
import { getManilaDate } from '../../lib/employeeRelatedApi'

function manilaInput(value: string): string {
  return new Date(new Date(value).getTime() + 8 * 60 * 60 * 1000).toISOString().slice(0, 23)
}

export default function HRPunchEditPanel({ onClose }: { onClose: () => void }) {
  const [employeeNo, setEmployeeNo] = useState('')
  const [workDate, setWorkDate] = useState(getManilaDate)
  const [records, setRecords] = useState<AttendanceDetailReportRecord[] | null>(null)
  const [selected, setSelected] = useState<AttendanceDetailReportRecord | null>(null)
  const [clockIn, setClockIn] = useState('')
  const [clockOut, setClockOut] = useState('')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setMessage('')
    setSelected(null)
    setRecords(null)
    try {
      const result = await fetchAttendanceDetailReport({
        from_date: workDate, to_date: workDate, employee_no: employeeNo.trim(), scope: 'organization',
      })
      setRecords(result.filter((record) => record.employee_no.toLowerCase() === employeeNo.trim().toLowerCase()))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not load attendance.')
    } finally {
      setBusy(false)
    }
  }

  function selectRecord(record: AttendanceDetailReportRecord) {
    if (!record.clock_in_at || !record.clock_out_at) return
    setSelected(record)
    setClockIn(manilaInput(record.clock_in_at))
    setClockOut(manilaInput(record.clock_out_at))
    setReason('')
    setError('')
    setMessage('')
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected?.attendance_id || !selected.clock_in_at || !selected.clock_out_at) return
    setBusy(true)
    setError('')
    setMessage('')
    try {
      await editAttendancePunches(selected.attendance_id, {
        work_date: selected.work_date,
        original_clock_in_at: selected.clock_in_at,
        original_clock_out_at: selected.clock_out_at,
        requested_clock_in_at: clockIn === manilaInput(selected.clock_in_at) ? selected.clock_in_at : `${clockIn}+08:00`,
        requested_clock_out_at: clockOut === manilaInput(selected.clock_out_at) ? selected.clock_out_at : `${clockOut}+08:00`,
        reason: reason.trim(),
      })
      setSelected(null)
      setRecords(null)
      setMessage('Punches saved. Recalculate and review cutoff attendance before finalizing.')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not edit attendance.')
    } finally {
      setBusy(false)
    }
  }

  const inputClass = 'mt-1 block w-full rounded-md border border-slate-300 px-3 py-2'
  const buttonClass = 'rounded-md border border-teal-300 px-3 py-2 text-sm font-semibold text-teal-800 hover:bg-teal-50 disabled:opacity-50'
  return (
    <section id="hr-punch-edit" className="mt-6 space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="text-lg font-bold text-slate-900">Edit clock-in / clock-out</h2>
          <p className="mt-1 text-sm text-slate-600">HR Admin may edit another employee’s existing punches after the shift ends and before the attendance approval deadline. Times are Philippine time.</p>
        </div>
        <button type="button" className={buttonClass} onClick={onClose}>Close</button>
      </div>
      <form onSubmit={search} className="flex flex-wrap items-end gap-3">
        <label className="text-sm font-semibold">Employee number
          <input className={inputClass} value={employeeNo} onChange={(event) => setEmployeeNo(event.target.value)} required disabled={busy} />
        </label>
        <label className="text-sm font-semibold">Work date
          <input className={inputClass} type="date" value={workDate} onChange={(event) => setWorkDate(event.target.value)} required disabled={busy} />
        </label>
        <button className={buttonClass} disabled={busy || !employeeNo.trim()}>Load attendance</button>
      </form>
      {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
      {message && <p role="status" className="text-sm text-emerald-700">{message}</p>}
      {records?.length === 0 && <p className="text-sm text-slate-600">No matching attendance found.</p>}
      {records?.map((record, index) => (
        <div key={record.attendance_id ?? index} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 p-3 text-sm">
          <span>{record.employee_no} - {record.employee_name} | {record.work_date} | {record.clock_in_at ? manilaInput(record.clock_in_at).replace('T', ' ') : 'Missing'} to {record.clock_out_at ? manilaInput(record.clock_out_at).replace('T', ' ') : 'Missing'}</span>
          <button type="button" className={buttonClass} disabled={busy || !record.attendance_id || !record.clock_in_at || !record.clock_out_at || record.is_merge_result} onClick={() => selectRecord(record)}>Edit punches</button>
        </div>
      ))}
      {selected && (
        <form onSubmit={save} className="space-y-3 rounded-lg bg-slate-50 p-4">
          <h3 className="font-bold">{selected.employee_no} - {selected.employee_name} ({selected.work_date})</h3>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-sm font-semibold">Clock-in
              <input className={inputClass} type="datetime-local" step="0.001" value={clockIn} onChange={(event) => setClockIn(event.target.value)} required disabled={busy} />
            </label>
            <label className="text-sm font-semibold">Clock-out
              <input className={inputClass} type="datetime-local" step="0.001" value={clockOut} onChange={(event) => setClockOut(event.target.value)} required disabled={busy} />
            </label>
          </div>
          <label className="block text-sm font-semibold">Reason for edit
            <textarea className={inputClass} value={reason} onChange={(event) => setReason(event.target.value)} maxLength={2000} required disabled={busy} />
          </label>
          <button className={buttonClass} disabled={busy || !reason.trim()}>Save corrected punches</button>
        </form>
      )}
      <p className="text-xs text-slate-500">Missing punches use attendance correction requests. Merged, locked, invalid or payroll-processed records cannot be edited here.</p>
    </section>
  )
}

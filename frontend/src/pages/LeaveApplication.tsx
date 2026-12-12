import { useEffect, useState, type FormEvent } from 'react'
import AttendanceDeadlines from '../components/common/AttendanceDeadlines'
import HelpLink from '../features/help/HelpLink'
import TopNav from '../components/dashboard/TopNav'
import type { NavView } from '../components/dashboard/TopNav'
import { useLogout } from '../hooks/useLogout'
import { fetchCurrentEmploymentAssignments } from '../lib/employeeRelatedApi'
import {
  createLeaveApplication,
  fetchLeaveTypes,
  fetchMyLeaveApplications,
  getAuthenticatedEmployeeId,
  minutesToLeaveUnits,
  previewLeaveDuration,
  submitLeaveApplication,
} from '../lib/leaveApi'
import type { LeaveApplication, LeaveDurationPreview, LeaveType } from '../lib/leaveApi'

interface Props {
  employeeName: string
  previewOnly?: boolean
  onNavigate?: (view: NavView) => void
  onLoggedOut?: () => void
}

function localDateTime(offsetDays: number, hour: number): string {
  const date = new Date()
  date.setDate(date.getDate() + offsetDays)
  date.setHours(hour, 0, 0, 0)
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function formatDateTime(value: string): string {
  return new Date(value).toLocaleString()
}

function unitLabel(unit: LeaveType['unit_type']): string {
  return unit.toLowerCase()
}

function formatDuration(minutes: number, unit: LeaveType['unit_type']): string {
  const value = minutesToLeaveUnits(minutes, unit)
  return `${value.toLocaleString(undefined, { maximumFractionDigits: 3 })} ${unitLabel(unit)}`
}

function applicationNumber(): string {
  return `LV-${Date.now()}-${crypto.randomUUID().slice(0, 8)}`
}

async function loadLeaveApplicationData(previewOnly: boolean) {
  if (previewOnly) {
    return { allTypes: [], activeTypes: [], applications: [] }
  }
  const employeeId = getAuthenticatedEmployeeId()
  if (!employeeId) {
    throw new Error('This account is not linked to an employee profile.')
  }
  const [assignments, myApplications] = await Promise.all([
    fetchCurrentEmploymentAssignments(employeeId),
    fetchMyLeaveApplications(),
  ])
  const assignment = assignments.find((item) => item.primary_location_id) ?? assignments[0]
  if (!assignment) {
    throw new Error('No active employment assignment was found, so company leave types cannot be loaded.')
  }
  const companyId = assignment.company_id
  const allTypes = (await fetchLeaveTypes({ companyId }))
    .filter((type) => type.company_id === companyId)
  return {
    allTypes,
    activeTypes: getActiveLeaveTypes(allTypes),
    applications: myApplications,
  }
}

function getActiveLeaveTypes(types: LeaveType[]): LeaveType[] {
  const now = new Date()
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
  return types.filter((type) =>
    type.is_active
    && type.status === 'ACTIVE'
    && type.effective_from <= today
    && (!type.effective_to || type.effective_to >= today),
  )
}

const inputClass = 'mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100'

export default function LeaveApplication({ employeeName, previewOnly = false, onNavigate, onLoggedOut }: Props) {
  const { logout } = useLogout({ onLoggedOut })
  const [leaveTypes, setLeaveTypes] = useState<LeaveType[]>([])
  const [allLeaveTypes, setAllLeaveTypes] = useState<LeaveType[]>([])
  const [applications, setApplications] = useState<LeaveApplication[]>([])
  const [leaveTypeId, setLeaveTypeId] = useState('')
  const [startAt, setStartAt] = useState(() => localDateTime(1, 9))
  const [endAt, setEndAt] = useState(() => localDateTime(1, 18))
  const [reason, setReason] = useState('')
  const [contactInformation, setContactInformation] = useState('')
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [submittingApplicationId, setSubmittingApplicationId] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [durationCheck, setDurationCheck] = useState<{
    key: string
    result?: LeaveDurationPreview
    error?: string
  } | null>(null)

  const startTime = new Date(startAt).getTime()
  const endTime = new Date(endAt).getTime()
  const checkKey = Number.isFinite(startTime) && Number.isFinite(endTime) && endTime > startTime
    ? `${startAt}|${endAt}`
    : ''
  const currentCheck = durationCheck?.key === checkKey ? durationCheck : null
  const checkingDuration = !previewOnly && Boolean(checkKey) && !currentCheck

  useEffect(() => {
    void loadLeaveApplicationData(previewOnly)
      .then(({ allTypes, activeTypes, applications: myApplications }) => {
        setAllLeaveTypes(allTypes)
        setLeaveTypes(activeTypes)
        setApplications(myApplications)
        setLeaveTypeId(activeTypes[0]?.id ?? '')
      })
      .catch((cause: unknown) => setError(cause instanceof Error ? cause.message : 'Could not load leave application data.'))
      .finally(() => setLoading(false))
  }, [previewOnly])

  useEffect(() => {
    if (previewOnly || !checkKey) return
    let active = true
    void previewLeaveDuration(new Date(startAt).toISOString(), new Date(endAt).toISOString())
      .then((result) => {
        if (active) setDurationCheck({ key: checkKey, result })
      })
      .catch((cause: unknown) => {
        if (active) setDurationCheck({
          key: checkKey,
          error: cause instanceof Error ? cause.message : 'Could not calculate the leave duration.',
        })
      })
    return () => { active = false }
  }, [previewOnly, checkKey, startAt, endAt])

  const selectedLeaveType = leaveTypes.find((type) => type.id === leaveTypeId)
  const requestedMinutes = currentCheck?.result?.requested_minutes

  async function submitDraft(applicationId: string) {
    setError('')
    setSuccess('')
    setSubmittingApplicationId(applicationId)
    try {
      const submittedApplication = await submitLeaveApplication(applicationId)
      setApplications((current) => current.map((application) =>
        application.id === submittedApplication.id ? submittedApplication : application,
      ))
      setSuccess('Leave application submitted to your assigned approver.')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not submit your leave application for approval.')
    } finally {
      setSubmittingApplicationId(null)
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setSuccess('')
    if (!selectedLeaveType) {
      setError('There are no active leave types available for application.')
      return
    }
    if (requestedMinutes === undefined || requestedMinutes <= 0) {
      setError('The leave period must cover scheduled work. Check the calculation and selected dates.')
      return
    }
    if (new Date(endAt) <= new Date(startAt)) {
      setError('The end date and time must be later than the start date and time.')
      return
    }
    const employeeId = getAuthenticatedEmployeeId()
    if (!employeeId) {
      setError('This account is not linked to an employee profile. Contact your administrator to link the account.')
      return
    }

    setSaving(true)
    try {
      const createdApplication = await createLeaveApplication({
        application_no: applicationNumber(),
        employee_id: employeeId,
        leave_type_id: selectedLeaveType.id,
        start_at: new Date(startAt).toISOString(),
        end_at: new Date(endAt).toISOString(),
        duration_type: selectedLeaveType.unit_type,
        requested_minutes: requestedMinutes,
        reason: reason.trim(),
        contact_information: contactInformation.trim() || null,
        status: 'DRAFT',
      })
      setApplications((current) => [createdApplication, ...current])
      setReason('')
      setContactInformation('')
      setSuccess('Leave application saved as a draft.')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save your leave application.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="min-h-screen bg-slate-100 pb-10">
      <TopNav employeeName={employeeName} activeView="leave-application" onNavigate={onNavigate} onSignOut={logout} />
      <main className="w-full px-4 pt-6 sm:px-6 lg:px-8">
        <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="text-xs font-bold uppercase tracking-wide text-indigo-600">Employee self-service</p>
            <h1 className="mt-1 flex items-center gap-2 text-2xl font-extrabold text-slate-900">Apply for Leave <HelpLink section="2.5" onNavigate={onNavigate} /></h1>
            <p className="mt-1 text-sm text-slate-500">
              Leave duration is calculated from your schedule. Your application is saved as a draft.
            </p>
          </div>
          <button
            type="button"
            onClick={() => onNavigate?.('dashboard')}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700"
          >
            Back to dashboard
          </button>
        </div>

        {previewOnly && (
          <p role="status" className="mb-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
            Employee dashboard preview: switch to an employee-linked account to load applications and submit a request.
          </p>
        )}

        {!previewOnly && <AttendanceDeadlines />}
        {error && <p role="alert" className="mb-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</p>}
        {success && <p role="status" className="mb-4 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{success}</p>}

        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
          {loading ? <p className="text-sm text-slate-500">Loading leave options…</p> : (
            <form onSubmit={(event) => void submit(event)} className="grid gap-4 sm:grid-cols-2">
              <label className="text-sm font-semibold text-slate-700">
                Leave type
                <select required value={leaveTypeId} onChange={(event) => setLeaveTypeId(event.target.value)} className={inputClass}>
                  {leaveTypes.length === 0 && <option value="">No active leave types</option>}
                  {leaveTypes.map((type) => <option key={type.id} value={type.id}>{type.leave_name} ({unitLabel(type.unit_type)})</option>)}
                </select>
              </label>
              <div className="text-sm font-semibold text-slate-700">
                Calculated duration
                <p className="mt-1 font-normal">
                  {selectedLeaveType && requestedMinutes !== undefined
                    ? `${formatDuration(requestedMinutes, selectedLeaveType.unit_type)} (${requestedMinutes} minutes)`
                    : 'Select valid dates to calculate.'}
                </p>
              </div>
              <label className="text-sm font-semibold text-slate-700">
                Start
                <input required type="datetime-local" value={startAt} onChange={(event) => { setDurationCheck(null); setStartAt(event.target.value) }} className={inputClass} />
              </label>
              <label className="text-sm font-semibold text-slate-700">
                End
                <input required type="datetime-local" value={endAt} onChange={(event) => { setDurationCheck(null); setEndAt(event.target.value) }} className={inputClass} />
              </label>
              {checkingDuration && (
                <p role="status" className="text-sm text-slate-600 sm:col-span-2">Calculating leave duration…</p>
              )}
              {currentCheck?.result && currentCheck.result.rest_days.length > 0 && (
                <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800 sm:col-span-2">
                  Rest days excluded: {currentCheck.result.rest_days.join(', ')}.
                </p>
              )}
              {currentCheck?.result && currentCheck.result.holidays.length > 0 && (
                <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800 sm:col-span-2">
                  Non-working holidays excluded: {currentCheck.result.holidays.join(', ')}.
                </p>
              )}
              {currentCheck?.result?.requested_minutes === 0 && (
                <p role="alert" className="text-sm text-rose-700 sm:col-span-2">This period covers no scheduled work; no leave application is required.</p>
              )}
              {currentCheck?.error && (
                <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700 sm:col-span-2">
                  Leave calculation unavailable: {currentCheck.error}
                </p>
              )}
              <p className="text-xs text-slate-500 sm:col-span-2">Only published holiday calendars and the assigned work location are used; missing calendar or location information is treated as an ordinary workday. Balance is deducted only upon approval.</p>
              <label className="text-sm font-semibold text-slate-700 sm:col-span-2">
                Reason
                <textarea required minLength={1} value={reason} onChange={(event) => setReason(event.target.value)} rows={3} className={inputClass} />
              </label>
              <label className="text-sm font-semibold text-slate-700 sm:col-span-2">
                Contact information during leave (optional)
                <textarea value={contactInformation} onChange={(event) => setContactInformation(event.target.value)} rows={2} className={inputClass} />
              </label>
              <div className="sm:col-span-2">
                <button
                  type="submit"
                  disabled={previewOnly || saving || loading || checkingDuration || !requestedMinutes || leaveTypes.length === 0}
                  className="rounded-lg bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {saving ? 'Saving…' : 'Save draft'}
                </button>
              </div>
            </form>
          )}
        </section>

        <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
          <h2 className="text-lg font-bold text-slate-900">My Leave Applications</h2>
          {applications.length === 0 ? (
            <p className="mt-3 text-sm text-slate-500">{loading ? 'Loading applications…' : 'No leave applications yet.'}</p>
          ) : (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full min-w-[760px] text-left text-sm">
                <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400">
                  <tr><th className="px-3 py-3">Application</th><th className="px-3 py-3">Leave type</th><th className="px-3 py-3">Dates</th><th className="px-3 py-3">Duration</th><th className="px-3 py-3">Pay breakdown</th><th className="px-3 py-3">Status</th></tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {applications.map((application) => {
                    const type = allLeaveTypes.find((item) => item.id === application.leave_type_id)
                    const unit = type?.unit_type ?? 'MINUTES'
                    const payBreakdown = application.status === 'APPROVED'
                      ? [
                        application.paid_minutes !== null
                          ? `With pay: ${formatDuration(application.paid_minutes, unit)}`
                          : null,
                        application.unpaid_minutes !== null
                          ? `Without pay: ${formatDuration(application.unpaid_minutes, unit)}`
                          : null,
                      ].filter((part): part is string => part !== null).join(' · ') || 'Not recorded'
                      : '—'
                    return (
                      <tr key={application.id}>
                        <td className="px-3 py-3 font-medium text-slate-800">{application.application_no}</td>
                        <td className="px-3 py-3 text-slate-600">{type?.leave_name ?? 'Leave type'}</td>
                        <td className="px-3 py-3 text-slate-600">{formatDateTime(application.start_at)} – {formatDateTime(application.end_at)}</td>
                        <td className="px-3 py-3 text-slate-600">{formatDuration(application.requested_minutes, unit)}</td>
                        <td className="px-3 py-3 text-slate-600">{payBreakdown}</td>
                        <td className="px-3 py-3">
                          <span className="rounded-full bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-700">{application.status}</span>
                          {application.status === 'DRAFT' && (
                            <button
                              type="button"
                              disabled={submittingApplicationId !== null}
                              onClick={() => void submitDraft(application.id)}
                              className="ml-2 rounded-md border border-indigo-200 px-2 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-50 disabled:cursor-not-allowed disabled:opacity-50"
                            >
                              {submittingApplicationId === application.id ? 'Submitting…' : 'Submit for approval'}
                            </button>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </main>
    </div>
  )
}

import { AxiosError } from 'axios'
import { apiClient } from './apiClient'
import {
  checkAttendanceBrowserRegistration,
  createAttendanceDeviceProof,
  registerAttendanceBrowser,
} from './attendanceDevice'
import type { ApiErrorEnvelope, ApiSuccessEnvelope } from '../types/auth'
import type { BreakResult, ClockResult, LastAttendance } from '../types/attendance'
import type { ApprovalReturnDashboardCode } from '../types/role'
import type {
  AttendanceLogEntry,
  OvertimeApplicationEntry,
  OvertimeApplicationType,
} from '../types/dashboard'

export interface AttendanceLocation {
  latitude: number
  longitude: number
  accuracyMeters: number
}

export { checkAttendanceBrowserRegistration, registerAttendanceBrowser }

export type ApprovedOvertimeSortKey = 'application' | 'employee' | 'type' | 'date' | 'payable_minutes'
export interface ApprovedOvertimeReturnPage {
  items: Array<{
    id: string
    application_no: string
    employee_no: string
    employee_name: string
    overtime_type: string
    attendance_date: string
    payable_minutes: number
  }>
  next_offset: number | null
}

export async function fetchApprovedOvertimeForReturn(
  fromDate: string, toDate: string, offset: number, sortBy: ApprovedOvertimeSortKey, sortDirection: 'asc' | 'desc',
  dashboardRoleCode: ApprovalReturnDashboardCode = 'HR_ADMIN',
): Promise<ApprovedOvertimeReturnPage> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<ApprovedOvertimeReturnPage>>('/attendance/overtime-applications/approved-for-return', {
      params: { dashboard_role_code: dashboardRoleCode, from_date: fromDate, to_date: toDate, offset, sort_by: sortBy, sort_direction: sortDirection },
    })
    return response.data.data
  } catch (error) {
    throw new Error(getAttendanceErrorMessage(error, 'Could not load approved overtime applications.'))
  }
}

export async function returnOvertimeForApproval(
  applicationId: string, reason: string, dashboardRoleCode: ApprovalReturnDashboardCode = 'HR_ADMIN',
): Promise<void> {
  try {
    await apiClient.post(`/attendance/overtime-applications/${encodeURIComponent(applicationId)}/return-for-approval`,
      { reason }, { params: { dashboard_role_code: dashboardRoleCode } })
  } catch (error) {
    throw new Error(getAttendanceErrorMessage(error, 'Could not return this overtime application for approval.'))
  }
}

// Relative path: nginx proxies /attendance/* to the FastAPI backend (see nginx/default.conf).
// user_id narrows the face match to a single enrollment row instead of scanning every employee.
export function getAttendanceErrorMessage(error: unknown, fallback: string): string {
  if (!(error instanceof AxiosError)) {
    return error instanceof Error ? error.message : fallback
  }

  const body = error.response?.data as ApiErrorEnvelope | undefined
  const detail: unknown = body?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    const messages = detail.flatMap((item: unknown) => {
      if (typeof item !== 'object' || item === null || !('msg' in item)) return []
      const message = item.msg
      if (typeof message !== 'string') return []
      const location = 'loc' in item && Array.isArray(item.loc)
        ? item.loc.filter((part): part is string | number => typeof part === 'string' || typeof part === 'number')
        : []
      return [`${location.length ? `${location.join(' → ')}: ` : ''}${message}`]
    })
    if (messages.length) return messages.join('; ')
  }

  return fallback
}

export interface AttendanceRangeRecalculationRequest {
  scope: 'own' | 'team' | 'employee'
  employee_id?: string
  from_date: string
  to_date: string
  dry_run?: boolean
}

export interface AttendanceRangeRecalculationRecord {
  attendance_id: string
  work_date: string
  status: 'PREVIEW' | 'UPDATED' | 'UNCHANGED' | 'SKIPPED'
  reason: string | null
  previous_expected_clock_in_at: string | null
  previous_expected_clock_out_at: string | null
  actual_clock_in_at: string | null
  actual_clock_out_at: string | null
  expected_clock_in_at: string | null
  expected_clock_out_at: string | null
  regular_overtime_minutes: number
  night_differential_overtime_minutes: number
  calculated_ot_minutes: number
  night_differential_minutes: number
  regular_night_differential_minutes: number
  previous_late_minutes: number
  late_minutes: number
  undertime_minutes: number
  excess_minutes_break: number
  minutes_worked: number | null
  break_calculation_details: {
    break_slot: 'FIRST_BREAK' | 'MEAL_BREAK' | 'SECOND_BREAK' | 'OT_BREAK'
    punch_out_at: string | null
    punch_in_at: string | null
    duration_minutes: number | null
    allowance_minutes: number | null
    excess_minutes: number
  }[]
}

export interface AttendanceRangeRecalculationResult {
  employee_id: string
  from_date: string
  to_date: string
  dry_run: boolean
  preview_count: number
  updated_count: number
  unchanged_count: number
  skipped_count: number
  records: AttendanceRangeRecalculationRecord[]
}

export async function recalculateAttendanceRange(
  payload: AttendanceRangeRecalculationRequest,
): Promise<AttendanceRangeRecalculationResult[]> {
  try {
    const response = await apiClient.post<ApiSuccessEnvelope<AttendanceRangeRecalculationResult[]>>(
      '/attendance/recalculate-range',
      { ...payload, dry_run: payload.dry_run ?? true },
    )
    return response.data.data
  } catch (error) {
    throw new Error(getAttendanceErrorMessage(error, 'Could not recalculate attendance.'))
  }
}

export async function clockAttendance(
  file: File,
  userId: string,
  clockOutConfirmed = false,
  location?: AttendanceLocation,
  browserApproved = true,
): Promise<ClockResult> {
  try {
    const formData = new FormData()
    formData.append('file', file, file.name)
    formData.append('user_id', String(userId))
    formData.append('clock_out_confirmed', String(clockOutConfirmed))
    if (browserApproved) {
      const proof = await createAttendanceDeviceProof(userId, 'CLOCK')
      formData.append('device_challenge_id', proof.challengeId)
      formData.append('device_signature', proof.signature)
    }
    if (location) {
      formData.append('latitude', String(location.latitude))
      formData.append('longitude', String(location.longitude))
      formData.append('gps_accuracy_meters', String(location.accuracyMeters))
    }

    const response = await apiClient.post<ApiSuccessEnvelope<ClockResult>>('/attendance/clock', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return response.data.data
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not record attendance. Please try again.'))
  }
}

export async function clockBreak(file: File, breakType: string, userId: string, location?: AttendanceLocation): Promise<BreakResult> {
  try {
    const proof = await createAttendanceDeviceProof(userId, 'BREAK')
    const formData = new FormData()
    formData.append('file', file, file.name)
    formData.append('break_type', breakType)
    formData.append('user_id', String(userId))
    formData.append('device_challenge_id', proof.challengeId)
    formData.append('device_signature', proof.signature)
    if (location) {
      formData.append('latitude', String(location.latitude))
      formData.append('longitude', String(location.longitude))
      formData.append('gps_accuracy_meters', String(location.accuracyMeters))
    }

    const response = await apiClient.post<ApiSuccessEnvelope<BreakResult>>('/attendance/clock-break', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    return response.data.data
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not record break. Please try again.'))
  }
}

export interface AttendanceClockPolicy {
  channel: 'kiosk' | 'mobile' | 'desktop'
  geofence_required: boolean
  client_ip: string | null
}

export async function fetchClockPolicy(): Promise<AttendanceClockPolicy> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<AttendanceClockPolicy>>('/attendance/clock-policy')
    return response.data.data
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not load the attendance clock policy.'))
  }
}

export async function fetchLastAttendance(userId: string): Promise<LastAttendance | null> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<LastAttendance | null>>('/attendance/last', {
      params: { user_id: userId },
    })
    return response.data.data
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not load the last attendance record.'))
  }
}

interface RecentAttendanceSnapshot {
  records: {
    attendance_id: string
    overtime_applications?: {
      id: string
      application_no: string
      overtime_type: OvertimeApplicationType
      requested_minutes: number
      supervisor_approved_minutes: number | null
      final_payable_minutes: number | null
      status: string
    }[]
    date: string
    expected_time_in?: string | null
    expected_time_out?: string | null
    time_in: string | null
    time_out: string | null
    minutes_worked: number | null
    late_minutes?: number
    undertime_minutes?: number
    excess_minutes_break?: number
    calculated_ot_minutes?: number
    overtime_hours?: number
    regular_overtime_minutes?: number
    regular_overtime_hours?: number
    night_differential_overtime_minutes?: number
    night_differential_overtime_hours?: number
    night_differential_minutes?: number
    night_differential_hours?: number
    overtime_request_status?: 'PENDING' | 'APPROVED' | 'REJECTED' | null
    requested_regular_overtime_minutes?: number
    requested_night_differential_overtime_minutes?: number
    requested_night_differential_minutes?: number
    approved_regular_overtime_minutes?: number
    approved_night_differential_overtime_minutes?: number
    approved_night_differential_minutes?: number
    is_late?: boolean
    is_undertime?: boolean
    status: AttendanceLogEntry['status']
  }[]
  weekly_hours_worked: number
  weekly_minutes_worked: number
  missed_clock_ins_this_month: number
  recorded_absence_dates: string[] | null
  refreshed_at: string
}

export interface AdminAttendanceException {
  employee_id: string
  employee_code: string
  employee_name: string
  supervisor_code: string
  supervisor_name: string
  work_date: string
  time_in: string | null
  time_out: string | null
}

export interface AdminPendingLeave {
  id: string
  application_no: string
  employee_id: string
  employee_code: string
  employee_name: string
  leave_type: string
  start_at: string
  end_at: string
  requested_minutes: number
  status: string
}

export interface AdminWeeklyHours {
  employee_id: string
  employee_code: string
  employee_name: string
  hours_worked: number
  minutes_worked: number
}

export interface AdminPunchSession {
  clock_in_at: string | null
  clock_out_at: string | null
  clock_in_location: string | null
}

export interface AdminPunchedEmployee {
  employee_id: string
  employee_code: string
  employee_name: string
  clock_in_at: string | null
  clock_out_at: string | null
  clock_in_location: string | null
  sessions?: AdminPunchSession[]
}

export interface AdminDashboardSnapshot {
  no_login: AdminAttendanceException[]
  no_logout: AdminAttendanceException[]
  pending_leaves: AdminPendingLeave[]
  weekly_hours: AdminWeeklyHours[]
  employees_punched_today: number
  punched_employees_today: AdminPunchedEmployee[]
  refreshed_at: string
}

export interface SupervisorInvalidAttendance {
  id: string
  employee_id: string
  employee_code: string
  employee_name: string
  work_date: string
  time_in: string | null
  time_out: string | null
}

export interface UnresolvedAttendanceApproval extends SupervisorInvalidAttendance {
  routing_error: string
}

export interface OvertimeApplicationInput {
  overtime_type: OvertimeApplicationType
  requested_start_at?: string
  requested_end_at?: string
  requested_minutes: number
  reason: string
  work_accomplished?: string | null
}

export interface OvertimePayrollCutoff {
  cutoff_code: string
  period_start: string
  period_end: string
}

export interface RestDayAttendanceOption {
  attendance_id: string
  date: string
  time_in: string
  time_out: string
  rest_day_work_minutes: number
}

export async function fetchRestDayAttendanceOptions(): Promise<RestDayAttendanceOption[]> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<RestDayAttendanceOption[]>>(
      '/attendance/rest-day-attendance-options',
    )
    return response.data.data
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not load eligible rest-day attendance.'))
  }
}

export async function fetchCurrentAttendancePayrollCutoff(): Promise<OvertimePayrollCutoff> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<OvertimePayrollCutoff>>(
      '/attendance/recalculation-default-range',
    )
    return response.data.data
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not load your current payroll cutoff dates.'))
  }
}

export async function fetchOvertimeAttendanceOptions(): Promise<{
  cutoff: OvertimePayrollCutoff
  entries: AttendanceLogEntry[]
  editingEntries: Record<string, AttendanceLogEntry>
}> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<{
      cutoff: OvertimePayrollCutoff
      records: RecentAttendanceSnapshot['records']
      editing_records: Record<string, RecentAttendanceSnapshot['records'][number]>
    }>>('/attendance/overtime-attendance-options')
    const toEntry = (record: RecentAttendanceSnapshot['records'][number]): AttendanceLogEntry => ({
      attendanceId: record.attendance_id,
      date: record.date,
      expectedTimeIn: record.expected_time_in,
      expectedTimeOut: record.expected_time_out,
      timeIn: record.time_in,
      timeOut: record.time_out,
      regularOvertimeMinutes: record.regular_overtime_minutes,
      nightDifferentialOvertimeMinutes: record.night_differential_overtime_minutes,
      nightDifferentialMinutes: record.night_differential_minutes,
      status: record.status,
    })
    return {
      cutoff: response.data.data.cutoff,
      entries: response.data.data.records.map(toEntry),
      editingEntries: Object.fromEntries(
        Object.entries(response.data.data.editing_records).map(([id, record]) => [id, toEntry(record)]),
      ),
    }
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not load completed attendance for the current payroll cutoff.'))
  }
}

export interface OvertimeApplication {
  id: string
  application_no: string
  attendance_record_id: string | null
  official_business_request_id?: string | null
  employee_id: string
  employee_code: string
  employee_name: string
  attendance_date: string
  requested_start_at: string
  requested_end_at: string
  potential_ot_minutes: number
  requested_minutes: number
  system_validated_minutes: number | null
  supervisor_approved_minutes: number | null
  final_payable_minutes: number | null
  break_preview: {
    deduction_minutes: number
    already_deducted: boolean
    schedule_date: string | null
    fallback_used: boolean
    estimated_payable_minutes: number
  } | null
  break_policy: {
    applied_deduction_minutes: number
    waived: boolean
    waiver_reason: string | null
  } | null
  overtime_type: OvertimeApplicationType
  reason: string
  rejection_reason?: string | null
  work_accomplished: string | null
  validation_status: string | null
  status: string
  payroll_posted: boolean
}

export async function submitOvertimeApplication(
  attendanceId: string,
  payload: OvertimeApplicationInput,
): Promise<OvertimeApplication> {
  try {
    const response = await apiClient.post<ApiSuccessEnvelope<OvertimeApplication>>(
      `/attendance/overtime-applications/${encodeURIComponent(attendanceId)}`,
      payload,
    )
    return response.data.data
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not submit the overtime application.'))
  }
}

export async function updateOvertimeApplication(
  applicationId: string,
  payload: OvertimeApplicationInput,
): Promise<OvertimeApplication> {
  try {
    const response = await apiClient.put<ApiSuccessEnvelope<OvertimeApplication>>(
      `/attendance/overtime-applications/${encodeURIComponent(applicationId)}`,
      payload,
    )
    return response.data.data
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not update the overtime application.'))
  }
}

export async function fetchPendingOvertimeApplications(): Promise<OvertimeApplication[]> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<OvertimeApplication[]>>(
      '/attendance/overtime-applications/pending',
    )
    return response.data.data
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not load pending overtime applications.'))
  }
}

export async function fetchMyOvertimeApplications(): Promise<OvertimeApplication[]> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<OvertimeApplication[]>>('/attendance/overtime-applications')
    if (!Array.isArray(response.data.data)) throw new Error('The overtime applications response was not a list.')
    return response.data.data
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not load your overtime applications.'))
  }
}

export async function decideOvertimeApplication(
  applicationId: string,
  decision: 'APPROVED' | 'REJECTED',
  supervisorApprovedMinutes: number,
  rejectionReason?: string,
  waiveBreak = false,
  breakWaiverReason?: string,
  expectedBreakMinutes?: number,
): Promise<OvertimeApplication> {
  try {
    const response = await apiClient.post<ApiSuccessEnvelope<OvertimeApplication>>(
      `/attendance/overtime-applications/${encodeURIComponent(applicationId)}/decision`,
      { decision, supervisor_approved_minutes: supervisorApprovedMinutes, rejection_reason: rejectionReason,
        waive_break: waiveBreak, break_waiver_reason: breakWaiverReason, expected_break_minutes: expectedBreakMinutes },
    )
    return response.data.data
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not save the overtime application decision.'))
  }
}

export async function fetchSupervisorInvalidAttendance(): Promise<SupervisorInvalidAttendance[]> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<SupervisorInvalidAttendance[]>>(
      '/attendance/supervisor/invalid-attendance',
    )
    return response.data.data
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not load invalid attendance for your team.'))
  }
}

export async function approveSupervisorInvalidAttendance(attendanceId: string): Promise<void> {
  try {
    await apiClient.post<ApiSuccessEnvelope<SupervisorInvalidAttendance>>(
      `/attendance/supervisor/invalid-attendance/${encodeURIComponent(attendanceId)}/approve`,
    )
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not approve this attendance record.'))
  }
}

export async function fetchUnresolvedAttendanceApprovals(): Promise<UnresolvedAttendanceApproval[]> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<UnresolvedAttendanceApproval[]>>(
      '/attendance/hr/unresolved-attendance-approvals',
    )
    return response.data.data
  } catch (err) {
    if (err instanceof AxiosError && err.response?.status === 404) {
      throw new Error(
        'Attendance approval routing is unavailable on the running backend. Complete the database upgrade and deploy the matching backend version.',
      )
    }
    throw new Error(getAttendanceErrorMessage(err, 'Could not load attendance routing alerts.'))
  }
}

export async function retryUnresolvedAttendanceApproval(attendanceId: string): Promise<void> {
  try {
    await apiClient.post<ApiSuccessEnvelope<boolean>>(
      `/attendance/hr/unresolved-attendance-approvals/${encodeURIComponent(attendanceId)}/retry`,
    )
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not assign an attendance approver.'))
  }
}

export type ApprovalResourceType =
  | 'overtime_application' | 'leave_application' | 'official_business_request'
  | 'attendance_correction' | 'invalid_attendance' | 'emergency_schedule_request' | 'schedule_upload_batch'

export interface UnresolvedApproval {
  id: string
  resource_type: ApprovalResourceType
  resource_id: string
  employee_name: string
  employee_code: string
  routing_error: string
  created_at: string
}

export interface UnresolvedApprovals {
  records: UnresolvedApproval[]
  approvers: Array<{ employee_id: string; label: string }>
  can_manage: boolean
}

export async function fetchUnresolvedApprovals(): Promise<UnresolvedApprovals> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<UnresolvedApprovals>>('/attendance/approval-routing/unresolved')
    return response.data.data
  } catch (error) {
    if (error instanceof AxiosError && error.response?.status === 404) {
      throw new Error('Approval routing alerts are unavailable on this backend. Deploy the matching backend version after the reviewed database upgrade.')
    }
    throw new Error(getAttendanceErrorMessage(error, 'Could not load approval routing alerts.'))
  }
}

export async function recoverUnresolvedApproval(
  routeId: string, approverEmployeeId?: string, reason?: string,
): Promise<void> {
  try {
    const response = await apiClient.post<ApiSuccessEnvelope<{
      routing_mode: 'ORG_UNIT' | 'UNRESOLVED'; routing_error: string | null
    }>>(`/attendance/approval-routing/${encodeURIComponent(routeId)}/recover`, {
      approver_employee_id: approverEmployeeId || null, reason: reason || null,
    })
    if (response.data.data.routing_mode === 'UNRESOLVED') {
      throw new Error(response.data.data.routing_error || 'No independent approver could be assigned. Contact HR.')
    }
  } catch (error) {
    throw new Error(getAttendanceErrorMessage(error, 'Could not assign an independent approver.'))
  }
}

export async function fetchAdminDashboardSnapshot(): Promise<AdminDashboardSnapshot> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<AdminDashboardSnapshot>>('/attendance/admin-dashboard')
    return response.data.data
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not load administrator dashboard details.'))
  }
}

export async function fetchAdminPunchedEmployees(workDate: string): Promise<AdminPunchedEmployee[]> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<AdminPunchedEmployee[]>>(
      '/attendance/admin-dashboard/punched-employees',
      { params: { work_date: workDate } },
    )
    return response.data.data
  } catch (error) {
    throw new Error(getAttendanceErrorMessage(error, 'Could not load employees who punched on this date.'))
  }
}

export async function fetchTeamDashboardSnapshot(): Promise<AdminDashboardSnapshot> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<AdminDashboardSnapshot>>('/attendance/team-dashboard')
    return response.data.data
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not load team dashboard details.'))
  }
}

export interface SupervisorAttendancePunchLocation {
  attendance_id: string
  employee_code: string
  employee_name: string
  work_date: string
  action: 'CLOCK_IN' | 'CLOCK_OUT'
  punched_at: string
  latitude: number
  longitude: number
  accuracy_meters: number | null
}

export interface SupervisorAttendanceLocations {
  company_id: string
  employee_code: string
  work_date: string
  punches: SupervisorAttendancePunchLocation[]
}

export interface SupervisorTeamEmployee {
  employee_id: string
  employee_code: string
  employee_name: string
}

export async function fetchSupervisorTeamEmployees(): Promise<SupervisorTeamEmployee[]> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<SupervisorTeamEmployee[]>>(
      '/attendance/supervisor/team-employees',
    )
    return response.data.data
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not load your team employees.'))
  }
}

export async function fetchSupervisorAttendanceLocations(
  employeeCode: string,
  workDate: string,
): Promise<SupervisorAttendanceLocations> {
  try {
    const response = await apiClient.post<ApiSuccessEnvelope<SupervisorAttendanceLocations>>(
      '/attendance/supervisor/attendance-locations',
      { employee_code: employeeCode, work_date: workDate },
    )
    return response.data.data
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not load attendance punch locations.'))
  }
}

export async function fetchRecentAttendanceSnapshot(): Promise<{
  entries: AttendanceLogEntry[]
  weeklyHoursWorked: number
  missedClockInsThisMonth: number
  recordedAbsenceDates: string[]
  refreshedAt: string
}> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<RecentAttendanceSnapshot>>('/attendance/recent', {
      params: { force_refresh: true },
    })
    if (!Array.isArray(response.data.data.recorded_absence_dates)) {
      throw new Error('Recorded absence dates are unavailable. Please try again after the dashboard is updated.')
    }
    return {
      entries: response.data.data.records.map((record) => ({
        date: record.date,
        attendanceId: record.attendance_id,
        overtimeApplications: (record.overtime_applications ?? []).map((application): OvertimeApplicationEntry => ({
          id: application.id,
          applicationNo: application.application_no,
          overtimeType: application.overtime_type,
          requestedMinutes: application.requested_minutes,
          supervisorApprovedMinutes: application.supervisor_approved_minutes,
          finalPayableMinutes: application.final_payable_minutes,
          status: application.status,
        })),
        expectedTimeIn: record.expected_time_in,
        expectedTimeOut: record.expected_time_out,
        timeIn: record.time_in,
        timeOut: record.time_out,
        minutesWorked: record.minutes_worked,
        lateMinutes: record.late_minutes ?? 0,
        undertimeMinutes: record.undertime_minutes ?? 0,
        excessMinutesBreak: record.excess_minutes_break ?? 0,
        calculatedOtMinutes: record.calculated_ot_minutes ?? 0,
        overtimeHours: record.overtime_hours ?? 0,
        regularOvertimeMinutes: record.regular_overtime_minutes ?? 0,
        regularOvertimeHours: record.regular_overtime_hours ?? 0,
        nightDifferentialOvertimeMinutes: record.night_differential_overtime_minutes ?? 0,
        nightDifferentialOvertimeHours: record.night_differential_overtime_hours ?? 0,
        nightDifferentialMinutes: record.night_differential_minutes ?? 0,
        nightDifferentialHours: record.night_differential_hours ?? 0,
        overtimeRequestStatus: record.overtime_request_status,
        requestedRegularOvertimeMinutes: record.requested_regular_overtime_minutes ?? 0,
        requestedNightDifferentialOvertimeMinutes: record.requested_night_differential_overtime_minutes ?? 0,
        requestedNightDifferentialMinutes: record.requested_night_differential_minutes ?? 0,
        approvedRegularOvertimeMinutes: record.approved_regular_overtime_minutes ?? 0,
        approvedNightDifferentialOvertimeMinutes: record.approved_night_differential_overtime_minutes ?? 0,
        approvedNightDifferentialMinutes: record.approved_night_differential_minutes ?? 0,
        isLate: record.is_late ?? record.status === 'late',
        isUndertime: record.is_undertime ?? false,
        status: record.status,
      })),
      weeklyHoursWorked: response.data.data.weekly_minutes_worked / 60,
      missedClockInsThisMonth: response.data.data.missed_clock_ins_this_month,
      recordedAbsenceDates: response.data.data.recorded_absence_dates,
      refreshedAt: response.data.data.refreshed_at,
    }
  } catch (err) {
    throw new Error(getAttendanceErrorMessage(err, 'Could not load recent attendance.'))
  }
}

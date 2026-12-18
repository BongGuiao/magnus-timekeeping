import { apiClient } from './apiClient'
import { getAttendanceErrorMessage } from './attendanceApi'
import type { ApiSuccessEnvelope } from '../types/auth'
import { downloadAuditCsv, type AuditSortDirection } from './auditCsv'

export type AttendanceAuditSort = 'punched_at' | 'outcome' | 'accuracy_meters' | 'location_name' | 'distance_from_previous_meters' | 'indicators'

const query = (
  employeeCode: string, fromDate: string, toDate: string, sortBy: AttendanceAuditSort, direction: AuditSortDirection,
) => ({
  employee_code: employeeCode, from_date: fromDate, to_date: toDate, sort_by: sortBy, sort_direction: direction,
})

export interface AttendanceAuditEntry {
  id: string
  work_date: string
  punched_at: string
  action: 'CLOCK_IN' | 'CLOCK_OUT'
  outcome: 'RECORDED' | 'REJECTED'
  record_status: string | null
  corrected_at: string | null
  latitude: number | null
  longitude: number | null
  accuracy_meters: number | null
  location_name: string | null
  client_channel: string | null
  rule_code: string | null
  reason: string | null
  repeated_coordinate_count: number
  previous_event_id: string | null
  distance_from_previous_meters: number | null
  speed_from_previous_kmh: number | null
  indicators: Array<{ code: string; level: 'info' | 'review'; message: string }>
}

export interface AttendanceAuditResult {
  company_id: string
  company_code: string
  employee_code: string
  employee_name: string
  from_date: string
  to_date: string
  recorded_count: number
  rejected_count: number
  review_count: number
  missing_gps_count: number
  entries: AttendanceAuditEntry[]
}

export async function fetchAttendanceAudit(
  employeeCode: string, fromDate: string, toDate: string,
  sortBy: AttendanceAuditSort = 'punched_at', direction: AuditSortDirection = 'asc',
): Promise<AttendanceAuditResult> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<AttendanceAuditResult>>('/attendance/audit/patterns', {
      params: query(employeeCode, fromDate, toDate, sortBy, direction),
    })
    return response.data.data
  } catch (error) {
    throw new Error(getAttendanceErrorMessage(error, 'Could not load attendance audit evidence.'))
  }

}

export function exportAttendanceAudit(
  review: AttendanceAuditResult, sortBy: AttendanceAuditSort, direction: AuditSortDirection,
): Promise<void> {
  return downloadAuditCsv('/attendance/audit/patterns/export',
    query(review.employee_code, review.from_date, review.to_date, sortBy, direction),
    `attendance-audit-${review.from_date}-${review.to_date}.csv`)
}

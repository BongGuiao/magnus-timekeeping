import { AxiosError } from 'axios'
import { apiClient } from './apiClient'
import type { ApiSuccessEnvelope } from '../types/auth'

export interface OfflineReviewEvent {
  event_id: string
  user_id: string
  employee_code: string | null
  clock_trusted: boolean
  action: string
  sequence: number
  captured_at: string
  received_at: string
  reason: string | null
  payload: { latitude: number; longitude: number; accuracy: number; device_uuid: string }
}

export interface OfflineAttendanceRecord {
  id: string
  work_date: string
  record_status: string
  is_absent: boolean
  clock_in_at: string | null
  clock_out_at: string | null
  clock_in_corrected: boolean
  clock_out_corrected: boolean
  first_break_out_at: string | null
  first_break_in_at: string | null
  meal_break_out_at: string | null
  meal_break_in_at: string | null
  second_break_out_at: string | null
  second_break_in_at: string | null
  ot_break_out_at: string | null
  ot_break_in_at: string | null
}

export interface OfflineReviewAttendance {
  from_date: string
  to_date: string
  records: OfflineAttendanceRecord[]
}

export type OfflineAuditScope = 'auditor' | 'hr' | 'team'
export type OfflineAuditState = 'all' | 'pending' | 'closed' | 'accepted' | 'rejected'

export interface OfflineAuditEvent {
  event_id: string
  employee_code: string | null
  action: string | null
  captured_at: string
  received_at: string
  status: 'NEEDS_REVIEW' | 'ACCEPTED' | 'REJECTED'
  reason: string | null
  clock_trusted: boolean | null
  attendance_id: string | null
  reviewed_at: string | null
  reviewer_code: string | null
  review_notes: string | null
  location: {
    latitude: number | null
    longitude: number | null
    accuracy_meters: number | null
    geofences: Array<{
      name: string | null
      location_type: string | null
      shape: string | null
      radius_meters: number | null
      distance_meters: number | null
      fits_snapshot: boolean | null
    }>
  }
}

export async function fetchOfflineAudit(
  scope: OfflineAuditScope, fromDate: string, toDate: string,
  state: OfflineAuditState, employeeCode: string, offset: number,
): Promise<{ items: OfflineAuditEvent[]; next_offset: number | null }> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<{ items: OfflineAuditEvent[]; next_offset: number | null }>>(
      '/attendance/audit/offline',
      { params: {
        scope, from_date: fromDate, to_date: toDate, state, offset, limit: 50,
        ...(employeeCode.trim() ? { employee_code: employeeCode.trim() } : {}),
      } },
    )
    return response.data.data
  } catch (error) {
    return rethrow(error)
  }
}

interface OfflineApprovalResult {
  event_id: string
  status: 'ACCEPTED'
  attendance_id: string
}

function rethrow(error: unknown): never {
  if (error instanceof AxiosError) {
    throw new Error(typeof error.response?.data?.detail === 'string'
      ? error.response.data.detail : 'Offline attendance review could not reach the server.')
  }
  throw error
}

export async function fetchOfflineReviewEvents(employeeCode = ''): Promise<OfflineReviewEvent[]> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<OfflineReviewEvent[]>>('/attendance/offline/events', {
      params: {
        review: true,
        limit: 50,
        ...(employeeCode.trim() ? { employee_code: employeeCode.trim() } : {}),
      },
    })
    return response.data.data
  } catch (error) {
    return rethrow(error)
  }
}

export async function fetchOfflineReviewAttendance(eventId: string): Promise<OfflineReviewAttendance> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<OfflineReviewAttendance>>(
      `/attendance/offline/events/${encodeURIComponent(eventId)}/attendance`,
    )
    return response.data.data
  } catch (error) {
    return rethrow(error)
  }
}

export async function disapproveOfflineEvent(eventId: string, notes: string): Promise<void> {
  try {
    const response = await apiClient.post<ApiSuccessEnvelope<{ event_id: string; status: string; attendance_id: string | null }>>(
      `/attendance/offline/events/${eventId}/disapprove`, { notes },
    )
    const result = response.data.data
    if (result.event_id !== eventId || result.status !== 'REJECTED' || result.attendance_id !== null) {
      throw new Error('The server did not confirm the disapproval. Refresh the review list before retrying.')
    }
  } catch (error) {
    rethrow(error)
  }
}

export async function approveOfflineEvent(eventId: string, notes: string): Promise<void> {
  try {
    const response = await apiClient.post<ApiSuccessEnvelope<OfflineApprovalResult>>(
      `/attendance/offline/events/${eventId}/approve`,
      { notes, capture_time_confirmed: true },
    )
    const result = response.data.data
    if (result.event_id !== eventId || result.status !== 'ACCEPTED' || !result.attendance_id) {
      throw new Error('The server did not confirm an applied attendance punch. Refresh the review list before retrying.')
    }
  } catch (error) {
    rethrow(error)
  }
}

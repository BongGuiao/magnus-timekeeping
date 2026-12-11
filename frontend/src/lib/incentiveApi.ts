import { apiClient } from './apiClient'
import { getAttendanceErrorMessage } from './attendanceApi'
import type { ApiSuccessEnvelope } from '../types/auth'

const BASE_PATH = '/attendance/early-out-incentives'

export type IncentiveStatus = 'PENDING' | 'APPROVED' | 'REJECTED' | 'CANCELLED'

export interface IncentiveOption {
  attendance_record_id: string
  work_date: string
  expected_clock_in_at: string | null
  expected_clock_out_at: string | null
  clock_in_at: string
  clock_out_at: string
  late_minutes: number
  undertime_minutes: number
  total_minutes: number
}

export interface IncentiveApplication {
  id: string
  application_no: string
  employee_id: string
  employee_code: string
  employee_name: string
  attendance_record_id: string
  work_date: string
  clock_in_at: string | null
  clock_out_at: string | null
  late_minutes: number
  undertime_minutes: number
  total_minutes: number
  approved_minutes: number | null
  job_order_reference: string
  accomplishment_remarks: string
  status: IncentiveStatus
  rejection_reason: string | null
  approved_at: string | null
  row_version: number
  created_at: string
}

export interface IncentiveInput {
  attendance_record_id: string
  job_order_reference: string
  accomplishment_remarks: string
}

async function request<T>(action: () => Promise<{ data: ApiSuccessEnvelope<T> }>, fallback: string): Promise<T> {
  try {
    return (await action()).data.data
  } catch (error) {
    throw new Error(getAttendanceErrorMessage(error, fallback))
  }
}

export function fetchIncentiveOptions(): Promise<IncentiveOption[]> {
  return request(
    () => apiClient.get<ApiSuccessEnvelope<IncentiveOption[]>>(`${BASE_PATH}/options`),
    'Could not load attendance days you can file for.',
  )
}

export function fetchMyIncentiveApplications(): Promise<IncentiveApplication[]> {
  return request(
    () => apiClient.get<ApiSuccessEnvelope<IncentiveApplication[]>>(BASE_PATH),
    'Could not load your early-out incentive applications.',
  )
}

export function createIncentiveApplication(payload: IncentiveInput): Promise<IncentiveApplication> {
  return request(
    () => apiClient.post<ApiSuccessEnvelope<IncentiveApplication>>(BASE_PATH, payload),
    'Could not submit the early-out incentive application.',
  )
}

export function cancelIncentiveApplication(id: string, rowVersion: number): Promise<IncentiveApplication> {
  return request(
    () => apiClient.post<ApiSuccessEnvelope<IncentiveApplication>>(`${BASE_PATH}/${id}/cancel`, { row_version: rowVersion }),
    'Could not cancel the early-out incentive application.',
  )
}

export function fetchPendingIncentiveApplications(): Promise<IncentiveApplication[]> {
  return request(
    () => apiClient.get<ApiSuccessEnvelope<IncentiveApplication[]>>(`${BASE_PATH}/pending`),
    'Could not load pending early-out incentive applications.',
  )
}

export function decideIncentiveApplication(
  id: string,
  decision: 'APPROVED' | 'REJECTED',
  rowVersion: number,
  rejectionReason?: string,
): Promise<IncentiveApplication> {
  return request(
    () => apiClient.post<ApiSuccessEnvelope<IncentiveApplication>>(`${BASE_PATH}/${id}/decision`, {
      decision,
      row_version: rowVersion,
      rejection_reason: rejectionReason,
    }),
    'Could not save the early-out incentive decision.',
  )
}

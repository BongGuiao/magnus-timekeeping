import { apiClient } from './apiClient'
import { getAttendanceErrorMessage } from './attendanceApi'
import type { ApiSuccessEnvelope } from '../types/auth'
import { downloadAuditCsv, type AuditSortDirection } from './auditCsv'

export type ApplicationCategory = 'ALL' | 'OT' | 'OB' | 'CORRECTION' | 'LEAVE' | 'EMERGENCY' | 'INCENTIVE' | 'SCHEDULE_UPLOAD' | 'INVALID_ATTENDANCE'
export type MonthBasis = 'SUBMISSION' | 'DECISION' | 'WORK'
export type ApplicationStatus = 'PENDING' | 'APPROVED' | 'REJECTED' | 'CANCELLED' | 'ARCHIVED' | 'DELETED'
export type ApplicationAuditSort = 'employee_name' | 'reference' | 'work_from' | 'filing_month_at' | 'status' | 'reviewer' | 'decision_at'

const filterQuery = (filters: ApplicationAuditFilters) => ({
  month: filters.month, category: filters.category, basis: filters.basis,
  employee_code: filters.employeeCode.trim() || undefined,
  reviewer_code: filters.reviewerCode.trim() || undefined,
})

const query = (
  filters: ApplicationAuditFilters, status: ApplicationStatus | null, sortBy: ApplicationAuditSort, direction: AuditSortDirection,
) => ({
  ...filterQuery(filters),
  application_status: status ?? undefined, sort_by: sortBy, sort_direction: direction,
})

export interface ApplicationAuditFilters {
  month: string
  category: ApplicationCategory
  basis: MonthBasis
  employeeCode: string
  reviewerCode: string
}

export interface ApplicationAuditItem {
  id: string
  resource_type: string
  category: ApplicationCategory
  category_label: string
  reference: string
  company_code: string
  employee_code: string | null
  employee_name: string | null
  status: ApplicationStatus
  created_at: string | null
  submitted_at: string | null
  submission_time_known: boolean
  work_from: string | null
  work_to: string | null
  decision_at: string | null
  decision_by: string | null
  assigned_reviewer: string | null
  history_started_at: string | null
  status_recorded_at: string | null
  reason: string | null
}

export interface ApplicationAuditReport {
  month: string
  basis: MonthBasis
  companies: string[]
  summary: {
    total: number
    pending: number
    approved: number
    rejected: number
    cancelled: number
    other: number
    average_decision_hours: number | null
    turnaround_samples: number
    submission_time_missing: number
  }
  categories: Array<{
    category: ApplicationCategory
    label: string
    total: number
    pending: number
    approved: number
    rejected: number
    cancelled: number
    other: number
  }>
  items: ApplicationAuditItem[]
  filtered_count: number
  page: number
  page_size: number
}

export interface ApplicationDetailField {
  label: string
  value: string | null
  kind: 'text' | 'datetime'
}

export interface ApplicationAuditDetail {
  application: ApplicationAuditItem
  created_by: string | null
  fields: ApplicationDetailField[]
  review_remarks: string | null
  history_complete: boolean
  events: Array<{
    id: number
    action: string
    at: string
    actor: string | null
    actor_code: string | null
    previous_status: string | null
    status: string | null
    reason: string | null
    changes: ApplicationDetailField[]
  }>
}

export async function fetchApplicationAudit(
  filters: ApplicationAuditFilters, status: ApplicationStatus | null = null, page = 1,
  sortBy: ApplicationAuditSort = 'filing_month_at', direction: AuditSortDirection = 'desc',
): Promise<ApplicationAuditReport> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<ApplicationAuditReport>>('/attendance/audit/applications', {
      params: {
        ...query(filters, status, sortBy, direction), page, page_size: 25,
      },
    })
    return response.data.data
  } catch (error) {
    throw new Error(getAttendanceErrorMessage(error, 'Could not load application analytics.'))
  }

}

export function exportApplicationAudit(
  filters: ApplicationAuditFilters, status: ApplicationStatus | null, sortBy: ApplicationAuditSort, direction: AuditSortDirection,
): Promise<void> {
  return downloadAuditCsv('/attendance/audit/applications/export', query(filters, status, sortBy, direction),
    `application-audit-${filters.month}.csv`)
}

export function exportApplicationCategories(filters: ApplicationAuditFilters): Promise<void> {
  return downloadAuditCsv('/attendance/audit/applications/categories/export', filterQuery(filters),
    `application-audit-categories-${filters.month}.csv`)
}

export async function fetchApplicationAuditDetail(item: ApplicationAuditItem): Promise<ApplicationAuditDetail> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<ApplicationAuditDetail>>(
      `/attendance/audit/applications/${encodeURIComponent(item.resource_type)}/${encodeURIComponent(item.id)}`,
    )
    return response.data.data
  } catch (error) {
    throw new Error(getAttendanceErrorMessage(error, 'Could not load application history.'))
  }
}

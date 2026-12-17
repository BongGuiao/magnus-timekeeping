import { AxiosError } from 'axios'
import { apiClient } from './apiClient'
import type { ApiErrorEnvelope, ApiSuccessEnvelope } from '../types/auth'

export type HRAnalyticsKind = 'headcount' | 'attendance' | 'overtime' | 'readiness' | 'completeness'
export type AnalyticsCell = string | number | null
export type AnalyticsFormat = 'text' | 'integer' | 'hours' | 'money' | 'percent'

export interface AnalyticsColumn {
  key: string
  label: string
  format: Exclude<AnalyticsFormat, 'percent'>
}

export interface AnalyticsRow {
  id: string
  values: Record<string, AnalyticsCell>
}

export interface AnalyticsTable {
  title: string
  description: string
  columns: AnalyticsColumn[]
  rows: AnalyticsRow[]
  totals: Record<string, AnalyticsCell>
}

export interface AnalyticsMetric {
  label: string
  value: string | number | null
  format: Exclude<AnalyticsFormat, 'text'>
  detail: string
}

export interface AnalyticsChart {
  title: string
  unit: string
  kind: 'bar' | 'trend'
  points: { label: string; value: string | number }[]
}

export interface HRAnalyticsReport {
  report: HRAnalyticsKind
  title: string
  company_name: string
  period_start: string
  period_end: string
  as_of: string
  generated_at: string
  basis: string
  metrics: AnalyticsMetric[]
  charts: AnalyticsChart[]
  tables: AnalyticsTable[]
  warnings: string[]
}

export async function fetchHRAnalytics(
  report: HRAnalyticsKind, year: number, month: number, refresh = false,
): Promise<HRAnalyticsReport> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<HRAnalyticsReport>>(
      `/payroll/reports/analytics/${report}`,
      { params: { year, month, refresh } },
    )
    return response.data.data
  } catch (error: unknown) {
    if (error instanceof AxiosError) {
      const detail: unknown = (error.response?.data as ApiErrorEnvelope | undefined)?.detail
      throw new Error(typeof detail === 'string' ? detail : 'Could not load HR analytics. Please try again.')
    }
    throw error
  }
}

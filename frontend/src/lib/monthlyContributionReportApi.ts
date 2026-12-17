import { AxiosError } from 'axios'
import { apiClient } from './apiClient'
import type { ApiErrorEnvelope, ApiSuccessEnvelope } from '../types/auth'

export interface ContributionAmounts {
  sss_employee: string | null
  sss_employer: string | null
  philhealth_employee: string | null
  philhealth_employer: string | null
  pagibig_employee: string | null
  pagibig_employer: string | null
  withholding_tax: string | null
}

export interface ContributionIdentifiers {
  sss_no: string | null
  philhealth_no: string | null
  pagibig_no: string | null
  tin_no: string | null
}

export interface MonthlyContributionEmployee extends ContributionAmounts, ContributionIdentifiers {
  employee_id: string
  employee_no: string
  employee_name: string
  warnings: string[]
}

export interface ContributionPayrollGroup {
  id: string
  name: string
}

export interface MonthlyContributionReport {
  company_name: string
  year: number
  month: number
  payroll_group_id: string | null
  payroll_groups: ContributionPayrollGroup[]
  employees: MonthlyContributionEmployee[]
  totals: ContributionAmounts
}

export async function fetchMonthlyContributions(
  year: number,
  month: number,
  payrollGroupId: string,
): Promise<MonthlyContributionReport> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<MonthlyContributionReport>>(
      '/payroll/reports/monthly-contributions',
      { params: { year, month, payroll_group_id: payrollGroupId || undefined } },
    )
    return response.data.data
  } catch (error: unknown) {
    if (error instanceof AxiosError) {
      const detail: unknown = (error.response?.data as ApiErrorEnvelope | undefined)?.detail
      throw new Error(typeof detail === 'string' ? detail : 'Could not load monthly contributions.')
    }
    throw error
  }
}

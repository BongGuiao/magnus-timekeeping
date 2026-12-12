import { AxiosError } from 'axios'
import { apiClient } from './apiClient'
import type { ApiErrorEnvelope, ApiSuccessEnvelope } from '../types/auth'

export interface AnnualTaxCertificateEmployerOption {
  id: string
  legal_name: string
}

export interface PriorEmployerDeclaration {
  has_prior_employer: boolean
  employer_name: string | null
  employer_tin: string | null
  employer_address: string | null
  taxable_compensation: string
  non_taxable_compensation: string
  tax_withheld: string
}

export interface AnnualTaxCertificateEmployee {
  employee_id: string
  employee_no: string
  employee_name: string
  tin_no: string | null
  birth_date: string | null
  address: string | null
  gross_compensation: string
  taxable_compensation: string
  exempt_benefits: string
  employee_contributions: string
  tax_withheld: string
  hired_in_tax_year: boolean
  prior_employer: PriorEmployerDeclaration | null
  missing_fields: string[]
}

export interface AnnualTaxCertificateReport {
  tax_year: number
  employer: {
    legal_name: string
    tax_id: string | null
    address: string | null
  }
  employees: AnnualTaxCertificateEmployee[]
}

export type TaxCertificateDashboardRole = 'HR_ADMIN' | 'EMPLOYEE'

function reportError(error: unknown, fallback: string): never {
  if (error instanceof AxiosError) {
    const detail = (error.response?.data as ApiErrorEnvelope | undefined)?.detail as unknown
    if (Array.isArray(detail)) {
      const messages = detail.map((item: { msg?: string }) => item.msg?.replace(/^Value error, /, '')).filter(Boolean)
      throw new Error(messages.join(' ') || fallback)
    }
    throw new Error(typeof detail === 'string' ? detail : fallback)
  }
  throw error
}

export async function fetchAnnualTaxCertificateEmployers(
  taxYear: number,
  dashboardRoleCode: TaxCertificateDashboardRole,
): Promise<AnnualTaxCertificateEmployerOption[]> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<AnnualTaxCertificateEmployerOption[]>>(
      '/payroll/reports/annual-tax-certificates/companies',
      { params: { dashboard_role_code: dashboardRoleCode, tax_year: taxYear } },
    )
    return response.data.data
  } catch (error) {
    return reportError(error, 'Could not load employers for annual tax certificates.')
  }
}

export async function fetchAnnualTaxCertificates(
  companyId: string,
  taxYear: number,
  dashboardRoleCode: TaxCertificateDashboardRole,
): Promise<AnnualTaxCertificateReport> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<AnnualTaxCertificateReport>>(
      '/payroll/reports/annual-tax-certificates',
      {
        params: {
          company_id: companyId,
          tax_year: taxYear,
          dashboard_role_code: dashboardRoleCode,
        },
      },
    )
    return response.data.data
  } catch (error) {
    return reportError(error, 'Could not load the annual tax certificate report.')
  }
}

export async function savePriorEmployerDeclaration(
  employeeId: string,
  taxYear: number,
  declaration: PriorEmployerDeclaration,
): Promise<PriorEmployerDeclaration> {
  try {
    const response = await apiClient.put<ApiSuccessEnvelope<PriorEmployerDeclaration>>(
      '/payroll/reports/annual-tax-certificates/prior-employer',
      declaration,
      { params: { employee_id: employeeId, tax_year: taxYear, dashboard_role_code: 'HR_ADMIN' } },
    )
    return response.data.data
  } catch (error) {
    return reportError(error, 'Could not save prior-employer details.')
  }
}

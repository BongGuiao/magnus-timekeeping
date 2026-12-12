import { apiClient } from '../../../lib/apiClient'
import type { ApiSuccessEnvelope } from '../../../types/auth'
import { payrollComponentLabels } from '../domain/payroll'
import { toPayslip } from '../domain/payslip'
import type { Payslip } from '../domain/payslip'
import { rethrowApiError } from './HttpPayrollRepository'

export async function fetchEmployeePayslip(cutoffId: string, employeeId: string): Promise<Payslip> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<Record<string, unknown>>>('/payroll/payslip', {
      params: { cutoff_id: cutoffId, employee_id: employeeId },
    })
    return toPayslip(response.data.data, payrollComponentLabels)
  } catch (error) {
    return rethrowApiError(error, 'Could not load the payslip.')
  }
}

export async function fetchMyPayslip(cutoffId: string): Promise<Payslip> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<Record<string, unknown>>>('/payroll/payslip/mine', {
      params: { cutoff_id: cutoffId },
    })
    return toPayslip(response.data.data, payrollComponentLabels)
  } catch (error) {
    return rethrowApiError(error, 'Could not load your payslip.')
  }
}

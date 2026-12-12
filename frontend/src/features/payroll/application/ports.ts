import type {
  EmployeeYtdTaxBalanceImportRow,
  CompensationInput,
  BenefitType,
  BenefitTypeInput,
  EmployeeBenefitEntitlement,
  EmployeeBenefitEntitlementInput,
  EmployeeBenefitDeduction,
  EmployeeBenefitDeductionInput,
  EmployeeLoan,
  EmployeeLoanInput,
  EmployeeLoanRestructureInput,
  CutoffBenefit,
  CutoffBenefitInput,
  CutoffBenefitUploadRow,
  CutoffBenefitUploadResult,
  ContributionBracket,
  ContributionBracketInput,
  ContributionSchedule,
  ContributionScheduleInput,
  EmployeeCompensation,
  EmployeeYtdTaxBalance,
  EarningRule,
  GrossPayRun,
  PayrollComponentCode,
  PayrollCutoffOption,
  PayrollEmployeeOption,
  PayrollGroupOption,
  PayrollSystemParameters,
  StatutoryProgram,
  ThirteenthMonthRun,
  WithholdingTaxBracket,
  WithholdingTaxBracketInput,
  WithholdingTaxSchedule,
  WithholdingTaxScheduleInput,
} from '../domain/payroll'
import type { EmploymentAssignment } from '../../../types/employeeRelated'

export interface PayrollRepository {
  listEmployees(): Promise<PayrollEmployeeOption[]>
  listCompanyEmploymentAssignments(companyId: string): Promise<EmploymentAssignment[]>
  listPayrollGroups(companyId: string): Promise<PayrollGroupOption[]>
  listCutoffs(payrollGroupId: string): Promise<PayrollCutoffOption[]>
  listCompensations(payrollGroupId: string, employeeId?: string): Promise<EmployeeCompensation[]>
  createCompensation(input: CompensationInput): Promise<EmployeeCompensation>
  updateCompensation(compensationId: string, input: CompensationInput): Promise<EmployeeCompensation>
  listEarningRules(payrollGroupId: string): Promise<EarningRule[]>
  saveEarningRule(
    payrollGroupId: string,
    componentCode: PayrollComponentCode,
    multiplier: number,
  ): Promise<EarningRule>
  calculateGrossPay(cutoffId: string): Promise<GrossPayRun>
  getCurrentGrossPayRun(cutoffId: string): Promise<GrossPayRun | null>
  approvePayrollCutoff(cutoffId: string): Promise<void>
  unlockPayrollCutoff(cutoffId: string): Promise<void>
  listContributionSchedules(programCode?: StatutoryProgram): Promise<ContributionSchedule[]>
  getContributionSchedule(scheduleId: string): Promise<ContributionSchedule>
  createContributionSchedule(input: ContributionScheduleInput): Promise<ContributionSchedule>
  updateContributionSchedule(scheduleId: string, input: ContributionScheduleInput): Promise<ContributionSchedule>
  deleteContributionSchedule(scheduleId: string): Promise<void>
  copyContributionSchedule(scheduleId: string, effectiveFrom?: string): Promise<ContributionSchedule>
  activateContributionSchedule(scheduleId: string): Promise<ContributionSchedule>
  retireContributionSchedule(scheduleId: string): Promise<ContributionSchedule>
  listContributionBrackets(scheduleId: string): Promise<ContributionBracket[]>
  getContributionBracket(bracketId: string): Promise<ContributionBracket>
  createContributionBracket(scheduleId: string, input: ContributionBracketInput): Promise<ContributionBracket>
  updateContributionBracket(bracketId: string, input: ContributionBracketInput): Promise<ContributionBracket>
  deleteContributionBracket(bracketId: string): Promise<void>
  listWithholdingTaxSchedules(): Promise<WithholdingTaxSchedule[]>
  getPayrollSystemParameters(companyId: string): Promise<PayrollSystemParameters>
  updatePayrollSystemParameters(
    companyId: string,
    parameters: PayrollSystemParameters,
  ): Promise<PayrollSystemParameters>
  calculateThirteenthMonth(
    companyId: string,
    taxYear: number,
    coveredPeriodFrom: string,
    coveredPeriodTo: string,
  ): Promise<ThirteenthMonthRun>
  getWithholdingTaxSchedule(scheduleId: string): Promise<WithholdingTaxSchedule>
  createWithholdingTaxSchedule(input: WithholdingTaxScheduleInput): Promise<WithholdingTaxSchedule>
  updateWithholdingTaxSchedule(scheduleId: string, input: WithholdingTaxScheduleInput): Promise<WithholdingTaxSchedule>
  deleteWithholdingTaxSchedule(scheduleId: string): Promise<void>
  copyWithholdingTaxSchedule(scheduleId: string, effectiveFrom?: string): Promise<WithholdingTaxSchedule>
  activateWithholdingTaxSchedule(scheduleId: string): Promise<WithholdingTaxSchedule>
  retireWithholdingTaxSchedule(scheduleId: string): Promise<WithholdingTaxSchedule>
  listWithholdingTaxBrackets(scheduleId: string): Promise<WithholdingTaxBracket[]>
  getWithholdingTaxBracket(bracketId: string): Promise<WithholdingTaxBracket>
  createWithholdingTaxBracket(scheduleId: string, input: WithholdingTaxBracketInput): Promise<WithholdingTaxBracket>
  updateWithholdingTaxBracket(bracketId: string, input: WithholdingTaxBracketInput): Promise<WithholdingTaxBracket>
  deleteWithholdingTaxBracket(bracketId: string): Promise<void>
  listBenefitTypes(payrollGroupId: string): Promise<BenefitType[]>
  createBenefitType(input: BenefitTypeInput): Promise<BenefitType>
  updateBenefitType(benefitTypeId: string, input: BenefitTypeInput): Promise<BenefitType>
  setBenefitTypeActive(benefitTypeId: string, isActive: boolean): Promise<BenefitType>
  listEmployeeBenefitEntitlements(payrollGroupId: string): Promise<EmployeeBenefitEntitlement[]>
  createEmployeeBenefitEntitlement(input: EmployeeBenefitEntitlementInput): Promise<EmployeeBenefitEntitlement>
  updateEmployeeBenefitEntitlement(
    entitlementId: string,
    input: EmployeeBenefitEntitlementInput,
  ): Promise<EmployeeBenefitEntitlement>
  setEmployeeBenefitEntitlementActive(
    entitlementId: string,
    isActive: boolean,
  ): Promise<EmployeeBenefitEntitlement>
  listCutoffBenefits(cutoffId: string): Promise<CutoffBenefit[]>
  createCutoffBenefit(input: CutoffBenefitInput): Promise<CutoffBenefit>
  updateCutoffBenefit(entryId: string, input: CutoffBenefitInput): Promise<CutoffBenefit>
  uploadCutoffBenefits(
    cutoffId: string,
    rows: CutoffBenefitUploadRow[],
  ): Promise<CutoffBenefitUploadResult>
  uploadCutoffDeductions(
    cutoffId: string,
    rows: CutoffBenefitUploadRow[],
  ): Promise<CutoffBenefitUploadResult>
  deleteCutoffBenefit(entryId: string): Promise<void>
  listEmployeeBenefitDeductions(payrollGroupId: string): Promise<EmployeeBenefitDeduction[]>
  createEmployeeBenefitDeduction(input: EmployeeBenefitDeductionInput): Promise<EmployeeBenefitDeduction>
  updateEmployeeBenefitDeduction(
    deductionId: string,
    input: EmployeeBenefitDeductionInput,
  ): Promise<EmployeeBenefitDeduction>
  setEmployeeBenefitDeductionActive(
    deductionId: string,
    isActive: boolean,
  ): Promise<EmployeeBenefitDeduction>
  listEmployeeLoans(payrollGroupId: string): Promise<EmployeeLoan[]>
  createEmployeeLoan(input: EmployeeLoanInput): Promise<EmployeeLoan>
  retireEmployeeLoan(loanId: string): Promise<EmployeeLoan>
  restructureEmployeeLoan(
    loanId: string,
    input: EmployeeLoanRestructureInput,
  ): Promise<EmployeeLoan>
  getEmployeeYtdTaxBalance(employeeId: string, taxYear: number): Promise<EmployeeYtdTaxBalance | null>
  saveEmployeeYtdTaxBalance(balance: EmployeeYtdTaxBalance): Promise<EmployeeYtdTaxBalance>
  importEmployeeYtdTaxBalances(rows: EmployeeYtdTaxBalanceImportRow[]): Promise<number>
}

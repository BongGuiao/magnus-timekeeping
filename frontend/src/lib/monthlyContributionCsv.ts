import type { ContributionAmounts, ContributionIdentifiers, MonthlyContributionReport } from './monthlyContributionReportApi'

export const CONTRIBUTION_VIEWS = ['All programs', 'SSS', 'PhilHealth', 'Pag-IBIG', 'WTax'] as const
export type ContributionView = typeof CONTRIBUTION_VIEWS[number]

const COLUMNS: { key: keyof ContributionAmounts; label: string; view: ContributionView }[] = [
  { key: 'sss_employee', label: 'SSS EE', view: 'SSS' },
  { key: 'sss_employer', label: 'SSS ER', view: 'SSS' },
  { key: 'philhealth_employee', label: 'PhilHealth EE', view: 'PhilHealth' },
  { key: 'philhealth_employer', label: 'PhilHealth ER', view: 'PhilHealth' },
  { key: 'pagibig_employee', label: 'Pag-IBIG EE', view: 'Pag-IBIG' },
  { key: 'pagibig_employer', label: 'Pag-IBIG ER', view: 'Pag-IBIG' },
  { key: 'withholding_tax', label: 'WTax', view: 'WTax' },
]

const IDENTIFIER_COLUMNS: { key: keyof ContributionIdentifiers; label: string; view: ContributionView }[] = [
  { key: 'sss_no', label: 'SSS number', view: 'SSS' },
  { key: 'philhealth_no', label: 'PhilHealth number', view: 'PhilHealth' },
  { key: 'pagibig_no', label: 'Pag-IBIG MID number', view: 'Pag-IBIG' },
  { key: 'tin_no', label: 'TIN', view: 'WTax' },
]

export function contributionColumns(view: ContributionView) {
  return COLUMNS.filter((column) => view === 'All programs' || column.view === view)
}

export function contributionIdentifierColumns(view: ContributionView) {
  return IDENTIFIER_COLUMNS.filter((column) => view === 'All programs' || column.view === view)
}

function csvCell(value: string): string {
  if (/^[\t\r\n]/.test(value) || (/^[=+\-@]/.test(value.trimStart()) && !/^-?\d+(\.\d+)?$/.test(value))) {
    throw new Error('Cannot export a value that could be interpreted as a spreadsheet formula.')
  }
  return /[",\r\n]/.test(value) ? `"${value.replaceAll('"', '""')}"` : value
}

export function monthlyContributionCsv(report: MonthlyContributionReport, view: ContributionView): string {
  const columns = contributionColumns(view)
  const identifierColumns = contributionIdentifierColumns(view)
  const group = report.payroll_groups.find((item) => item.id === report.payroll_group_id)?.name ?? 'All payroll groups'
  const metadata = [report.company_name, `${report.year}-${String(report.month).padStart(2, '0')}`, group, view]
  const rows = [
    ['Company', 'Payment month', 'Payroll group', 'View', 'Employee number', 'Employee',
      ...identifierColumns.map((column) => column.label),
      ...columns.map((column) => column.label), 'Warnings'],
    ...report.employees.map((employee) => [
      ...metadata, employee.employee_no, employee.employee_name,
      ...identifierColumns.map((column) => employee[column.key] ?? 'Not recorded'),
      ...columns.map((column) => employee[column.key] ?? 'Incomplete'),
      employee.warnings.join(' | '),
    ]),
    [...metadata, '', 'TOTAL',
      ...identifierColumns.map(() => ''),
      ...columns.map((column) => report.totals[column.key] ?? 'Incomplete'),
      report.employees.some((employee) => employee.warnings.length > 0) ? 'Incomplete source data; review employee warnings.' : '',
    ],
  ]
  return '\uFEFF' + rows.map((row) => row.map(csvCell).join(',')).join('\r\n') + '\r\n'
}

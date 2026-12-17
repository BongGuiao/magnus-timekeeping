import type { EmployeeEntitlement, LeaveType, LeaveUnitType } from './leaveApi'

// Same columns and units as the entitlement import, so a download can be edited and uploaded back.
export const ENTITLEMENT_CSV_COLUMNS = [
  'employee_no', 'leave_code', 'entitlement_year',
  'opening_balance', 'granted', 'accrued', 'carryover', 'adjustment',
  'used', 'reserved', 'expired', 'converted',
] as const

const AMOUNT_FIELDS: [string, keyof EmployeeEntitlement][] = [
  ['opening_balance', 'opening_minutes'],
  ['granted', 'granted_minutes'],
  ['accrued', 'accrued_minutes'],
  ['carryover', 'carryover_minutes'],
  ['adjustment', 'adjustment_minutes'],
  ['used', 'used_minutes'],
  ['reserved', 'reserved_minutes'],
  ['expired', 'expired_minutes'],
  ['converted', 'converted_minutes'],
]

const MINUTES_PER_UNIT: Record<LeaveUnitType, number> = { MINUTES: 1, HOURS: 60, DAYS: 480 }

function cell(value: string | number): string {
  const text = String(value)
  // Prefixing formula-like text keeps spreadsheets from executing it.
  const safe = /^[=+\-@\t\r]/.test(text) && Number.isNaN(Number(text)) ? `'${text}` : text
  return /[",\r\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe
}

function amount(minutes: number, unit: LeaveUnitType): string {
  return String(Number((minutes / (MINUTES_PER_UNIT[unit] ?? 480)).toFixed(3)))
}

export function buildEmployeeEntitlementsCsv(
  employeeNo: string,
  entitlements: EmployeeEntitlement[],
  leaveTypes: LeaveType[],
): string {
  const typesById = new Map(leaveTypes.map((type) => [type.id, type]))
  const rows = entitlements
    .map((item) => ({ item, type: typesById.get(item.leave_type_id) }))
    .sort((left, right) => right.item.entitlement_year - left.item.entitlement_year
      || (left.type?.leave_code ?? '').localeCompare(right.type?.leave_code ?? ''))
    .map(({ item, type }) => {
      const unit = type?.unit_type ?? 'DAYS'
      return [
        employeeNo,
        type?.leave_code ?? item.leave_type_id,
        item.entitlement_year,
        ...AMOUNT_FIELDS.map(([, key]) => amount(Number(item[key]), unit)),
      ].map(cell).join(',')
    })
  return [ENTITLEMENT_CSV_COLUMNS.join(','), ...rows].join('\r\n') + '\r\n'
}

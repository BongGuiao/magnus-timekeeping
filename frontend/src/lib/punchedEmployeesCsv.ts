import type { AdminPunchedEmployee } from './attendanceApi'

export function formatPunchTime(timestamp: string | null): string {
  return timestamp
    ? new Date(timestamp).toLocaleTimeString('en-PH', {
      timeZone: 'Asia/Manila', hour: '2-digit', minute: '2-digit',
    })
    : '—'
}

function csvCell(value: string, header: string): string {
  if (/^[\t\r\n]/.test(value) || /^[=+\-@]/.test(value.trimStart())) {
    throw new Error(`Cannot export ${header}: its value could be interpreted as a spreadsheet formula.`)
  }
  return /[",\r\n]/.test(value) ? `"${value.replaceAll('"', '""')}"` : value
}

export function punchedEmployeesCsv(employees: AdminPunchedEmployee[]): string {
  const headers = ['Employee number', 'Employee', 'Clock in', 'Clock out', 'Clock-in location']
  const rows = employees.map((employee) => [
    employee.employee_code,
    employee.employee_name,
    employee.clock_in_at ? formatPunchTime(employee.clock_in_at) : '',
    employee.clock_out_at ? formatPunchTime(employee.clock_out_at) : '',
    employee.clock_in_location || 'Location not captured',
  ])
  return '\uFEFF' + [headers, ...rows]
    .map((row) => row.map((value, index) => csvCell(value, headers[index])).join(','))
    .join('\r\n') + '\r\n'
}

import type { AdminPunchedEmployee, AdminPunchSession } from './attendanceApi'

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

export function punchSessions(employee: AdminPunchedEmployee): AdminPunchSession[] {
  return employee.sessions?.length
    ? employee.sessions
    : [{
      clock_in_at: employee.clock_in_at,
      clock_out_at: employee.clock_out_at,
      clock_in_location: employee.clock_in_location,
    }]
}

export function punchedEmployeesCsv(employees: AdminPunchedEmployee[]): string {
  const headers = ['Employee number', 'Employee', 'Clock in', 'Clock out', 'Clock-in location']
  const rows = employees.flatMap((employee) => punchSessions(employee).map((session) => [
    employee.employee_code,
    employee.employee_name,
    session.clock_in_at ? formatPunchTime(session.clock_in_at) : '',
    session.clock_out_at ? formatPunchTime(session.clock_out_at) : '',
    session.clock_in_location || 'Location not captured',
  ]))
  return '\uFEFF' + [headers, ...rows]
    .map((row) => row.map((value, index) => csvCell(value, headers[index])).join(','))
    .join('\r\n') + '\r\n'
}

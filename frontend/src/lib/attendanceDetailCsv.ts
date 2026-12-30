import type { AttendanceDetailReportRecord } from './attendanceReportApi'
import { roundOvertimeMinutes } from './overtimePeriod'

const HEADERS = [
  'Work date',
  'Employee number',
  'Employee name',
  'Schedule code',
  'Scheduled clock in',
  'Scheduled clock out',
  'Actual clock in',
  'Actual clock out',
  'Work type',
  'Day type',
  'Attendance',
  'Record status',
  'Attendance ID',
  'Is merge result',
  'Worked hours',
  'Late hours',
  'Undertime hours',
  'Regular OT hours',
  'Night differential hours',
  'Night differential OT hours',
  'Approved OT hours',
  'Leave applications',
  'Overtime applications',
  'Official business requests',
]

function csvCell(value: string, header: string): string {
  if (/^[\t\r\n]/.test(value) || /^[=+\-@]/.test(value.trimStart())) {
    throw new Error(`Cannot export ${header}: its value could be interpreted as a spreadsheet formula.`)
  }
  return /[",\r\n]/.test(value) ? `"${value.replaceAll('"', '""')}"` : value
}

function formatTime(value: string | null): string {
  return value
    ? new Date(value).toLocaleTimeString('en-PH', {
      hour: '2-digit',
      minute: '2-digit',
      timeZone: 'Asia/Manila',
    })
    : ''
}

function hours(minutes: number | null | undefined): string {
  return minutes == null ? '' : (minutes / 60).toFixed(2)
}

function attendanceLabel(record: AttendanceDetailReportRecord): string {
  if (record.attendance_mode === 'SCHEDULE_CREDITED') return 'Schedule credited - no punch required'
  if (!record.attendance_id) return 'No punches'
  if (record.is_absent) return 'Absent'
  if (record.work_type === 'REST') return 'Worked - Rest day'
  if (record.day_type !== 'REG') return `${record.work_type} - ${record.day_type}`
  return record.record_status
}

function approvedOvertimeMinutes(record: AttendanceDetailReportRecord): number {
  return record.overtime_applications.reduce(
    (total, overtime) => total
      + (overtime.status === 'APPROVED'
        ? overtime.overtime_type === 'REST_DAY_WORK'
          ? Math.max(0, (overtime.payable_minutes ?? overtime.approved_minutes ?? 0) - 480)
          : overtime.payable_minutes ?? overtime.approved_minutes ?? 0
        : 0),
    0,
  )
}

function applications(record: AttendanceDetailReportRecord): [string, string, string] {
  const leave = record.leave_applications.map((item) =>
    `${item.application_no}: ${item.leave_type}, ${item.status}, paid ${hours(item.paid_minutes)} hrs, unpaid ${hours(item.unpaid_minutes)} hrs`,
  ).join(' | ')
  const overtime = record.overtime_applications.map((item) =>
    `${item.application_no}: ${item.overtime_type}, ${item.status}, approved ${hours(item.approved_minutes)} hrs, payable ${hours(item.payable_minutes)} hrs`,
  ).join(' | ')
  const officialBusiness = record.official_business_requests.map((item) =>
    `${item.request_no}: ${item.status}, ${formatTime(item.start_at)}-${formatTime(item.end_at)}, approved ${hours(item.approved_minutes)} hrs, credited ${hours(item.credited_minutes)} hrs`,
  ).join(' | ')
  return [leave, overtime, officialBusiness]
}

export function attendanceDetailCsv(records: AttendanceDetailReportRecord[]): string {
  const rows = records.map((record) => {
    const [leave, overtime, officialBusiness] = applications(record)
    return [
      record.work_date,
      record.employee_no,
      record.employee_name,
      record.schedule_code ?? '',
      formatTime(record.expected_clock_in_at),
      formatTime(record.expected_clock_out_at),
      formatTime(record.clock_in_at),
      formatTime(record.clock_out_at),
      record.work_type,
      record.day_type,
      attendanceLabel(record),
      record.record_status,
      record.attendance_id ?? '',
      record.is_merge_result ? 'Yes' : 'No',
      hours(record.worked_minutes),
      hours(record.late_minutes),
      hours(record.undertime_minutes),
      hours(roundOvertimeMinutes(record.regular_overtime_minutes)),
      hours(record.night_differential_minutes),
      hours(roundOvertimeMinutes(record.night_differential_overtime_minutes)),
      hours(approvedOvertimeMinutes(record)),
      leave,
      overtime,
      officialBusiness,
    ]
  })

  return '\uFEFF' + [HEADERS, ...rows]
    .map((row) => row.map((value, index) => csvCell(value, HEADERS[index] ?? 'value')).join(','))
    .join('\r\n') + '\r\n'
}

export function attendanceDetailFilename(fromDate: string, toDate: string): string {
  return `attendance-detail-${fromDate}-${toDate}.csv`
}

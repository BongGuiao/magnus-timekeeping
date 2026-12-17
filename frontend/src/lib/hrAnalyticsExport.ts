import type { AnalyticsCell, AnalyticsFormat, HRAnalyticsReport } from './hrAnalyticsApi'

export function formatAnalyticsValue(value: AnalyticsCell, format: AnalyticsFormat): string {
  if (value === null) return 'Incomplete'
  if (format === 'text') return String(value)
  return new Intl.NumberFormat('en-PH', {
    minimumFractionDigits: format === 'integer' ? 0 : 2,
    maximumFractionDigits: format === 'integer' ? 0 : 2,
  }).format(Number(value)) + (format === 'percent' ? '%' : '')
}

export function analyticsGeneratedAt(report: HRAnalyticsReport): string {
  return new Date(report.generated_at).toLocaleString('en-PH', { timeZone: 'Asia/Manila' }) + ' PHT'
}

function csvCell(value: AnalyticsCell): string {
  const text = value === null ? 'Incomplete' : String(value)
  if (/^[\t\r\n]/.test(text) || (/^[=+\-@]/.test(text.trimStart()) && !/^-?\d+(\.\d+)?$/.test(text))) {
    throw new Error('Cannot export a value that could be interpreted as a spreadsheet formula.')
  }
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text
}

export function hrAnalyticsCsv(report: HRAnalyticsReport, tableIndex?: number): string {
  const metadataHeaders = ['Company', 'Report', 'Period start', 'Period end', 'As of', 'Generated (PHT)', 'Basis', 'Confidentiality']
  const metadata = [
    report.company_name, report.title, report.period_start, report.period_end, report.as_of,
    analyticsGeneratedAt(report), report.basis, 'Confidential - HR Admin only',
  ]
  const notes = report.warnings.join(' | ')
  let rows: AnalyticsCell[][]
  if (tableIndex === undefined) {
    rows = [
      [...metadataHeaders, 'Metric', 'Value', 'Unit', 'Definition', 'Report notes'],
      ...report.metrics.map((metric) => [
        ...metadata, metric.label, metric.value, metric.format, metric.detail, notes,
      ]),
    ]
  } else {
    const table = report.tables[tableIndex]
    if (!table) throw new Error('The selected report table is not available.')
    rows = [
      [...metadataHeaders, 'Detail section', ...table.columns.map((column) => column.label), 'Report notes'],
      ...table.rows.map((row) => [
        ...metadata, table.title, ...table.columns.map((column) => row.values[column.key]), notes,
      ]),
    ]
    if (table.rows.length === 0) {
      rows.push([...metadata, `${table.title} - NO RECORDS`, ...table.columns.map(() => ''), notes])
    }
    if (Object.keys(table.totals).length > 0) {
      rows.push([
        ...metadata, `${table.title} - TOTAL`,
        ...table.columns.map((column) => Object.hasOwn(table.totals, column.key) ? table.totals[column.key] : ''),
        notes,
      ])
    }
  }
  return '\uFEFF' + rows.map((row) => row.map(csvCell).join(',')).join('\r\n') + '\r\n'
}

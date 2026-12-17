import { useEffect, useRef, useState } from 'react'
import { ChartColumn, ClipboardCheck, Clock3, Download, FileCheck2, Printer, RefreshCw, ShieldCheck, UsersRound } from 'lucide-react'
import DataTable, { type DataTableColumn } from '../components/common/DataTable'
import TopNav, { type NavView } from '../components/dashboard/TopNav'
import { useLogout } from '../hooks/useLogout'
import { getAvailableRoleCodes, getSelectedDashboardRoleCode } from '../types/role'
import {
  fetchHRAnalytics, type AnalyticsChart, type AnalyticsRow, type AnalyticsTable,
  type HRAnalyticsKind, type HRAnalyticsReport,
} from '../lib/hrAnalyticsApi'
import { analyticsGeneratedAt, formatAnalyticsValue, hrAnalyticsCsv } from '../lib/hrAnalyticsExport'

interface Props {
  employeeName: string
  onNavigate?: (view: NavView) => void
  onLoggedOut?: () => void
}

const REPORTS = [
  { key: 'headcount', label: 'Headcount', description: 'Workforce mix and recorded movement', icon: UsersRound },
  { key: 'attendance', label: 'Attendance Trends', description: 'Recorded absences and time exceptions', icon: ChartColumn },
  { key: 'overtime', label: 'Overtime', description: 'Applications and saved locked costs', icon: Clock3 },
  { key: 'readiness', label: 'Payroll Readiness', description: 'Preflight issues before approval', icon: ClipboardCheck },
  { key: 'completeness', label: 'Data Completeness', description: 'Missing fields and duplicate identifiers', icon: FileCheck2 },
] as const

function isHrAdmin(): boolean {
  return getSelectedDashboardRoleCode().trim().toUpperCase() === 'HR_ADMIN'
    && getAvailableRoleCodes().some((role) => role.trim().toUpperCase() === 'HR_ADMIN')
}

export function AnalyticsChartPanel({ chart }: { chart: AnalyticsChart }) {
  const maximum = Math.max(1, ...chart.points.map((point) => Number(point.value)))
  const points = chart.points.map((point, index) => ({
    ...point, x: chart.points.length === 1 ? 300 : 40 + index * 520 / (chart.points.length - 1),
    y: 145 - Number(point.value) * 120 / maximum,
  }))
  const bar = (point: AnalyticsChart['points'][number], index: number) => (
    <div key={`${point.label}-${index}`} className="space-y-1">
      <div className="flex items-start justify-between gap-4 text-xs">
        <span className="min-w-0 break-words text-slate-600">{point.label}</span>
        <span className="font-semibold tabular-nums text-slate-900">{Number(point.value).toLocaleString('en-PH')}</span>
      </div>
      <div className="h-2 overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
        <div className="h-full rounded-full bg-indigo-600" style={{ width: `${Number(point.value) * 100 / maximum}%` }} />
      </div>
    </div>
  )
  return (
    <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-5">
      <h3 className="font-semibold text-slate-900">{chart.title}</h3>
      <p className="mt-1 text-xs text-slate-500">{chart.unit}</p>
      {chart.points.length === 0 ? <p className="py-12 text-center text-sm text-slate-500">No recorded data for this chart.</p>
        : chart.kind === 'trend' ? (
          <>
            <svg viewBox="0 0 600 185" className="mt-4 w-full" role="img" aria-label={`${chart.title}, in ${chart.unit}. Exact values follow.`}>
              {(maximum === 1 ? [0, 1] : [0, 0.5, 1]).map((fraction) => (
                <g key={fraction}>
                  <line x1="40" x2="560" y1={145 - fraction * 120} y2={145 - fraction * 120} stroke="#e2e8f0" />
                  <text x="32" y={149 - fraction * 120} textAnchor="end" fill="#64748b" fontSize="11">
                    {(maximum * fraction).toLocaleString('en-PH', { maximumFractionDigits: 1 })}
                  </text>
                </g>
              ))}
              <polyline fill="none" stroke="#4f46e5" strokeWidth="3" points={points.map((point) => `${point.x},${point.y}`).join(' ')} />
              {points.map((point, index) => (
                <circle key={index} cx={point.x} cy={point.y} r="3" fill="#4f46e5">
                  <title>{`${point.label}: ${point.value} ${chart.unit}`}</title>
                </circle>
              ))}
              <text x="40" y="175" fill="#64748b" fontSize="11">{points[0].label}</text>
              <text x="560" y="175" textAnchor="end" fill="#64748b" fontSize="11">{points[points.length - 1].label}</text>
            </svg>
            <details className="mt-2 text-xs text-slate-600">
              <summary className="cursor-pointer font-medium text-indigo-700">View exact chart values</summary>
              <ul className="mt-2 grid gap-1 sm:grid-cols-2">
                {points.map((point, index) => <li key={index}>{point.label}: {point.value} {chart.unit}</li>)}
              </ul>
            </details>
          </>
        ) : (
          <div className="mt-5 space-y-4">
            {chart.points.slice(0, 8).map(bar)}
            {chart.points.length > 8 && (
              <details className="text-xs text-indigo-700">
                <summary className="cursor-pointer">View {chart.points.length - 8} more categories</summary>
                <div className="mt-4 space-y-4">{chart.points.slice(8).map(bar)}</div>
              </details>
            )}
          </div>
        )}
    </section>
  )
}

function DetailTable({ table, onExport }: { table: AnalyticsTable; onExport: () => void }) {
  const columns: DataTableColumn<AnalyticsRow>[] = table.columns.map((column) => ({
    key: column.key, header: column.label,
    value: (row) => row.values[column.key] === null ? null
      : column.format === 'text' ? String(row.values[column.key]) : Number(row.values[column.key]),
    render: (row) => formatAnalyticsValue(row.values[column.key], column.format),
    className: column.format === 'text'
      ? 'max-w-sm !whitespace-normal [overflow-wrap:anywhere]' : 'text-right tabular-nums',
  }))
  return (
    <section className="mt-7 min-w-0">
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-lg font-semibold">{table.title}</h3>
          <p className="mt-1 max-w-4xl text-sm text-slate-500">{table.description}</p>
        </div>
        <button type="button" onClick={onExport} className="analytics-interactive inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium hover:bg-slate-50">
          <Download size={15} aria-hidden="true" /> Export details CSV
          <span className="sr-only">: {table.title}</span>
        </button>
      </div>
      <div className="analytics-screen-table">
        <DataTable rows={table.rows} columns={columns} getRowKey={(row) => row.id} pageSize={15}
          searchPlaceholder={`Search ${table.title.toLowerCase()}`}
          emptyMessage="No saved records match this report and period." />
      </div>
      <div className="analytics-print-table hidden">
        <table>
          <thead><tr>{table.columns.map((column) => <th key={column.key} scope="col">{column.label}</th>)}</tr></thead>
          <tbody>
            {table.rows.map((row) => (
              <tr key={row.id}>{table.columns.map((column) => (
                <td key={column.key}>{formatAnalyticsValue(row.values[column.key], column.format)}</td>
              ))}</tr>
            ))}
            {table.rows.length === 0 && <tr><td colSpan={table.columns.length}>No saved records for this period.</td></tr>}
          </tbody>
        </table>
      </div>
      {Object.keys(table.totals).length > 0 && (
        <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-2 rounded-lg bg-slate-100 px-4 py-3 text-xs">
          <div className="font-semibold text-slate-600">All-record totals</div>
          {table.columns.filter((column) => Object.hasOwn(table.totals, column.key)).map((column) => (
            <div key={column.key} className="flex gap-2">
              <dt className="text-slate-500">{column.label}</dt>
              <dd className="font-semibold tabular-nums">{formatAnalyticsValue(table.totals[column.key], column.format)}</dd>
            </div>
          ))}
        </dl>
      )}
      <p className="analytics-interactive mt-2 text-xs text-slate-500">
        Search and pagination affect the on-screen table only. Totals, CSV and print include all {table.rows.length} records.
      </p>
    </section>
  )
}

export default function HRAnalytics({ employeeName, onNavigate, onLoggedOut }: Props) {
  const { logout } = useLogout({ onLoggedOut })
  const currentMonth = new Date().toLocaleString('sv-SE', { timeZone: 'Asia/Manila' }).slice(0, 7)
  const [kind, setKind] = useState<HRAnalyticsKind>('headcount')
  const [period, setPeriod] = useState(currentMonth)
  const [allowed, setAllowed] = useState(isHrAdmin)
  const [report, setReport] = useState<HRAnalyticsReport | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const version = useRef(0)

  function invalidateReport() {
    version.current += 1
    setReport(null)
    setLoading(false)
    setError(null)
  }

  useEffect(() => {
    const roleChanged = () => {
      invalidateReport()
      setAllowed(isHrAdmin())
    }
    window.addEventListener('dashboard-role-change', roleChanged)
    return () => {
      version.current += 1
      window.removeEventListener('dashboard-role-change', roleChanged)
    }
  }, [])

  async function generate(refresh = false) {
    if (!isHrAdmin()) {
      invalidateReport()
      setAllowed(false)
      setError('Only HR Admins in HR_ADMIN mode can view HR analytics.')
      return
    }
    const request = ++version.current
    const [year, month] = period.split('-').map(Number)
    setLoading(true)
    setError(null)
    setReport(null)
    try {
      const result = await fetchHRAnalytics(kind, year, month, refresh)
      if (request === version.current) setReport(result)
    } catch (loadError: unknown) {
      if (request === version.current) setError(loadError instanceof Error ? loadError.message : 'Could not load HR analytics.')
    } finally {
      if (request === version.current) setLoading(false)
    }
  }

  function exportCsv(tableIndex?: number) {
    if (!report || !isHrAdmin()) return
    setError(null)
    try {
      const blob = new Blob([hrAnalyticsCsv(report, tableIndex)], { type: 'text/csv;charset=utf-8;' })
      const url = URL.createObjectURL(blob)
      try {
        const link = document.createElement('a')
        link.href = url
        link.download = `hr-${report.report}-${report.period_start.slice(0, 7)}-${tableIndex === undefined ? 'summary' : `details-${tableIndex + 1}`}.csv`
        document.body.appendChild(link)
        link.click()
        link.remove()
      } finally {
        window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      }
    } catch (exportError: unknown) {
      setError(exportError instanceof Error ? exportError.message : 'Could not export HR analytics.')
    }
  }

  return (
    <div className="min-h-screen bg-slate-50 pb-10 text-slate-900">
      <style>{`
        @media print {
          @page { size: landscape; margin: 10mm; }
          body * { visibility: hidden !important; }
          .hr-analytics-document, .hr-analytics-document * { visibility: visible !important; }
          .hr-analytics-document { position: absolute; inset: 0; width: 100%; padding: 0 !important; font-size: 10px; }
          .hr-analytics-document .analytics-interactive, .hr-analytics-document .analytics-screen-table { display: none !important; }
          .hr-analytics-document .analytics-print-table { display: block !important; }
          .hr-analytics-document table { width: 100%; border-collapse: collapse; table-layout: fixed; font-size: 9px; }
          .hr-analytics-document th, .hr-analytics-document td { padding: 4px; border-bottom: 1px solid #cbd5e1; text-align: left; overflow-wrap: anywhere; }
          .hr-analytics-document thead { display: table-header-group; }
          .hr-analytics-document tr, .hr-analytics-document .analytics-kpi { break-inside: avoid; }
          .hr-analytics-document .analytics-kpis { grid-template-columns: repeat(5, minmax(0, 1fr)); }
          .hr-analytics-document p { font-size: 10px; line-height: 1.45; }
          .hr-analytics-document h2, .hr-analytics-document h3 { break-after: avoid; }
          .hr-analytics-document details > * { display: block; }
          .hr-analytics-document svg { max-height: 150px; }
        }
      `}</style>
      <div className="analytics-interactive">
        <TopNav employeeName={employeeName} activeView="hr-analytics" onNavigate={onNavigate} onSignOut={logout} />
      </div>
      <main className="mx-auto w-full max-w-[1600px] px-4 py-7 sm:px-6 lg:px-8">
        <header className="analytics-interactive mb-6 rounded-2xl bg-slate-900 px-6 py-6 text-white sm:px-8">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-indigo-200">Reports / Human Resources</p>
            <span className="inline-flex items-center gap-2 rounded-full bg-white/10 px-3 py-1 text-xs text-slate-200">
              <ShieldCheck size={14} aria-hidden="true" /> Confidential - HR Admin
            </span>
          </div>
          <h1 className="mt-3 text-3xl font-semibold tracking-tight">HR Analytics</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">
            A clear view of your workforce, attendance and payroll preparation. Read-only insights for your assigned company.
          </p>
        </header>
        {!allowed ? <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-5 text-rose-800">Only HR Admins in HR_ADMIN mode can view HR analytics.</p> : (
          <>
            <div role="tablist" aria-label="HR analytics reports" className="analytics-interactive grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
              {REPORTS.map((item) => {
                const Icon = item.icon
                const selected = item.key === kind
                return (
                  <button key={item.key} id={`analytics-tab-${item.key}`} type="button" role="tab"
                    aria-selected={selected} aria-controls="analytics-panel"
                    onClick={() => { invalidateReport(); setKind(item.key) }}
                    className={`min-w-0 rounded-xl border p-4 text-left transition focus-visible:outline-2 focus-visible:outline-indigo-600 ${selected ? 'border-indigo-500 bg-indigo-50 shadow-sm' : 'border-slate-200 bg-white hover:border-slate-400'}`}>
                    <Icon className={`mb-3 h-5 w-5 ${selected ? 'text-indigo-700' : 'text-slate-400'}`} aria-hidden="true" />
                    <span className="block text-sm font-semibold">{item.label}</span>
                    <span className="mt-1 block text-xs leading-5 text-slate-500">{item.description}</span>
                  </button>
                )
              })}
            </div>
            <form className="analytics-interactive my-5 flex flex-wrap items-end gap-4 rounded-xl border border-slate-200 bg-white p-5"
              onSubmit={(event) => { event.preventDefault(); void generate() }}>
              <div className="mr-auto min-w-0">
                <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Company - fixed by your account</p>
                <p className="mt-1 break-words text-sm font-semibold">{report?.company_name ?? 'Determined securely when you generate the report'}</p>
              </div>
              <label className="text-xs font-semibold text-slate-600">Report month
                <input type="month" required min="2000-01" max={currentMonth} value={period}
                  onChange={(event) => { invalidateReport(); setPeriod(event.target.value) }}
                  className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900" />
              </label>
              <button type="submit" disabled={loading} className="inline-flex items-center gap-2 rounded-lg bg-indigo-700 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-800 disabled:opacity-50">
                <ChartColumn size={16} aria-hidden="true" /> {loading ? 'Generating...' : 'Generate report'}
              </button>
              {report && <button type="button" onClick={() => { void generate(true) }}
                className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium">
                <RefreshCw size={15} aria-hidden="true" /> Refresh saved data
              </button>}
            </form>
            {error && <p role="alert" className="analytics-interactive mb-5 rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">{error}</p>}
            <div id="analytics-panel" role="tabpanel" aria-labelledby={`analytics-tab-${kind}`} aria-busy={loading}>
              {loading ? <p role="status" className="rounded-xl border border-slate-200 bg-white p-12 text-center text-sm text-slate-500">Generating your company-scoped report from saved records...</p>
                : !report ? <div className="rounded-xl border border-dashed border-slate-300 bg-white px-6 py-16 text-center">
                  <ChartColumn className="mx-auto mb-4 h-10 w-10 text-slate-300" aria-hidden="true" />
                  <h2 className="font-semibold">Select a month, then generate your report</h2>
                  <p className="mx-auto mt-2 max-w-lg text-sm leading-6 text-slate-500">
                    Nothing runs automatically. Reports use saved data, with a 60-second cache to reduce database load. No payroll calculations or employee records will be changed.
                  </p>
                </div> : (
                  <article className="hr-analytics-document rounded-xl border border-slate-200 bg-white p-5 sm:p-7">
                    <header className="border-b border-slate-200 pb-5">
                      <div className="flex flex-wrap items-start justify-between gap-4">
                        <div className="min-w-0">
                          <p className="text-xs font-semibold uppercase tracking-wider text-indigo-700">{report.company_name}</p>
                          <h2 className="mt-2 text-2xl font-semibold tracking-tight">{report.title}</h2>
                          <p className="mt-2 text-sm text-slate-600">Period: {report.period_start} to {report.period_end} / As of: {report.as_of}</p>
                        </div>
                        <div className="analytics-interactive flex flex-wrap gap-2">
                          <button type="button" onClick={() => exportCsv()} className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-xs font-medium">
                            <Download size={15} aria-hidden="true" /> Export summary CSV
                          </button>
                          <button type="button" onClick={() => { if (isHrAdmin()) window.print() }}
                            className="inline-flex items-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-xs font-medium">
                            <Printer size={15} aria-hidden="true" /> Print / Save PDF
                          </button>
                        </div>
                      </div>
                      <p className="mt-3 max-w-5xl text-sm leading-6 text-slate-500"><span className="font-medium text-slate-700">Reporting basis: </span>{report.basis}</p>
                      <p className="mt-2 text-xs text-slate-400">Generated {analyticsGeneratedAt(report)}. Saved report snapshots may be cached for up to 60 seconds.</p>
                    </header>
                    <dl className="analytics-kpis my-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
                      {report.metrics.map((metric) => (
                        <div key={metric.label} className="analytics-kpi min-w-0 rounded-xl border border-slate-200 bg-slate-50 p-4">
                          <dt className="text-xs font-medium leading-5 text-slate-500">{metric.label}</dt>
                          <dd className={`mt-2 break-words text-2xl font-semibold tracking-tight tabular-nums ${metric.value === null ? 'text-amber-700' : 'text-slate-900'}`}>
                            {formatAnalyticsValue(metric.value, metric.format)}
                          </dd>
                          <p className="mt-2 text-xs leading-5 text-slate-500">{metric.detail}</p>
                        </div>
                      ))}
                    </dl>
                    <div className={`grid gap-4 ${report.charts.length > 1 ? 'lg:grid-cols-2' : ''}`}>
                      {report.charts.map((chart) => <AnalyticsChartPanel key={chart.title} chart={chart} />)}
                    </div>
                    {report.tables.map((table, index) => (
                      <DetailTable key={`${report.generated_at}-${index}`} table={table} onExport={() => exportCsv(index)} />
                    ))}
                    {report.warnings.length > 0 && <aside className="mt-7 rounded-xl border border-amber-200 bg-amber-50 p-5">
                      <h3 className="text-sm font-semibold text-amber-900">Report notes & data limitations</h3>
                      <ul className="mt-2 list-disc space-y-2 pl-4 text-xs leading-5 text-amber-900">
                        {report.warnings.map((warning, index) => <li key={index}>{warning}</li>)}
                      </ul>
                    </aside>}
                    <footer className="mt-7 flex flex-wrap justify-between gap-2 border-t border-slate-200 pt-4 text-xs text-slate-500">
                      <span>Confidential - HR Admin only / {report.company_name}</span>
                      <span>Read-only management report / Generated {analyticsGeneratedAt(report)}</span>
                    </footer>
                  </article>
                )}
            </div>
          </>
        )}
      </main>
    </div>
  )
}

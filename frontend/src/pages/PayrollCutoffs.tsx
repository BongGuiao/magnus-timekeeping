import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ArrowDown, ArrowUp, Calculator, ChevronsUpDown, Download, Eye, Pencil, Plus, Search } from 'lucide-react'
import HelpLink from '../features/help/HelpLink'
import TopNav from '../components/dashboard/TopNav'
import type { NavView } from '../components/dashboard/TopNav'
import { useLogout } from '../hooks/useLogout'
import { useCompanySetupSelection } from '../hooks/useCompanySetupSelection'
import {
  calculatePayrollCutoff,
  createPayrollCutoff,
  createPayrollCutoffsForCompany,
  fetchPayrollCutoffResults,
  fetchPayrollCutoffs,
  updatePayrollCutoff,
} from '../lib/payrollCutoffApi'
import type { EmployeeCutoffResult, PayrollCutoff, PayrollCutoffPayload } from '../lib/payrollCutoffApi'
import { payrollCutoffResultsCsv, payrollCutoffResultsFilename } from '../lib/payrollCutoffCsv'
import { fetchPayrollGroups } from '../lib/payrollGroupApi'
import type { PayrollGroup } from '../lib/payrollGroupApi'

interface Props {
  employeeName: string
  onNavigate?: (view: NavView) => void
  onLoggedOut?: () => void
}

interface CutoffForm {
  payroll_group_id: string
  cutoff_code: string
  cutoff_half: 'FIRST_HALF' | 'SECOND_HALF' | ''
  period_start: string
  period_end: string
  pay_date: string
  attendance_deadline: string
  employee_filing_deadline: string
  status: string
  calculation_version: string
  export_batch_id: string
  is_active: boolean
}

type CutoffSortKey = 'cutoff' | 'period' | 'payDate' | 'deadlines' | 'status' | 'calculation'
type SortDirection = 'asc' | 'desc'

const blankForm: CutoffForm = {
  payroll_group_id: '',
  cutoff_code: '',
  cutoff_half: '',
  period_start: '',
  period_end: '',
  pay_date: '',
  attendance_deadline: '',
  employee_filing_deadline: '',
  status: 'SCHEDULED',
  calculation_version: '',
  export_batch_id: '',
  is_active: true,
}

const ALL_GROUPS_VALUE = 'ALL_GROUPS'

const inputClass = 'mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100'

function toLocalDateTime(value: string | null) {
  if (!value) return ''
  const date = new Date(value)
  const localDate = new Date(date.getTime() - date.getTimezoneOffset() * 60_000)
  return localDate.toISOString().slice(0, 16)
}

function toUtcDateTime(value: string) {
  return value ? new Date(value).toISOString() : null
}

function groupLabel(groupId: string, groups: PayrollGroup[]) {
  const group = groups.find((item) => item.id === groupId)
  return group ? `${group.payroll_group_code} — ${group.payroll_group_name}` : 'Payroll group unavailable'
}

function generatedCutoffCode(payrollGroupId: string, periodStart: string, periodEnd: string, groups: PayrollGroup[]) {
  const groupCode = payrollGroupId === ALL_GROUPS_VALUE
    ? 'ALL-GROUPS'
    : groups.find((group) => group.id === payrollGroupId)?.payroll_group_code
  if (!groupCode || !periodStart || !periodEnd) return ''
  const normalizedGroupCode = groupCode.trim().toUpperCase().replace(/[^A-Z0-9]+/g, '-')
  return `${normalizedGroupCode}-${periodStart.replaceAll('-', '')}-${periodEnd.replaceAll('-', '')}`
}

function formatDate(value: string) {
  const [year, month, day] = value.slice(0, 10).split('-')
  return `${month}-${day}-${year}`
}

function deadlineText(value: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return `${formatDate(value)} ${new Intl.DateTimeFormat('en-US', {
    timeStyle: 'short',
  }).format(date)}`
}

function formatMinutesAsHours(minutes: number) {
  return `${(minutes / 60).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} hr`
}

export default function PayrollCutoffs({ employeeName, onNavigate, onLoggedOut }: Props) {
  const { logout } = useLogout({ onLoggedOut })
  const { companyId } = useCompanySetupSelection()
  const [groups, setGroups] = useState<PayrollGroup[]>([])
  const [cutoffs, setCutoffs] = useState<PayrollCutoff[]>([])
  const [form, setForm] = useState<CutoffForm>(blankForm)
  const [editing, setEditing] = useState<PayrollCutoff | null>(null)
  const [isFormOpen, setIsFormOpen] = useState(false)
  const [search, setSearch] = useState('')
  const [sortKey, setSortKey] = useState<CutoffSortKey>('period')
  const [sortDirection, setSortDirection] = useState<SortDirection>('desc')
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [resultsCutoff, setResultsCutoff] = useState<PayrollCutoff | null>(null)
  const [results, setResults] = useState<EmployeeCutoffResult[]>([])
  const [resultsLoading, setResultsLoading] = useState(false)
  const [calculatingCutoffId, setCalculatingCutoffId] = useState<string | null>(null)
  const lastGeneratedCode = useRef<string | null>(null)

  useEffect(() => {
    setEditing(null)
    setIsFormOpen(false)
    setForm(blankForm)
    lastGeneratedCode.current = null
  }, [companyId])

  useEffect(() => {
    let current = true
    setLoading(true)
    const loadCompanyCutoffs = async () => {
      const companyGroups = companyId ? await fetchPayrollGroups(companyId) : []
      if (!current) return
      setGroups(companyGroups)
      const groupedCutoffs = await Promise.all(
        companyGroups.map((group) => fetchPayrollCutoffs(group.id)),
      )
      if (current) setCutoffs(groupedCutoffs.flat())
    }
    loadCompanyCutoffs()
      .catch((cause: unknown) => {
        if (current) setError(cause instanceof Error ? cause.message : 'Could not load payroll cutoffs.')
      })
      .finally(() => {
        if (current) setLoading(false)
      })
    return () => {
      current = false
    }
  }, [companyId])

  function setField<K extends keyof CutoffForm>(key: K, value: CutoffForm[K]) {
    setForm((current) => {
      const next = { ...current, [key]: value }
      if (!editing && (key === 'payroll_group_id' || key === 'period_start' || key === 'period_end')) {
        const generatedCode = generatedCutoffCode(
          next.payroll_group_id,
          next.period_start,
          next.period_end,
          groups,
        )
        if (
          generatedCode
          && (!current.cutoff_code || current.cutoff_code === lastGeneratedCode.current)
        ) {
          next.cutoff_code = generatedCode
          lastGeneratedCode.current = generatedCode
        }
      }
      return next
    })
  }

  function resetForm() {
    setEditing(null)
    setIsFormOpen(false)
    lastGeneratedCode.current = null
    setForm({
      ...blankForm,
      payroll_group_id: groups.find((group) => group.is_active && group.status === 'ACTIVE')?.id ?? '',
    })
    setError('')
    setSuccess('')
  }

  function beginEdit(cutoff: PayrollCutoff) {
    lastGeneratedCode.current = null
    setEditing(cutoff)
    setIsFormOpen(true)
    setForm({
      payroll_group_id: cutoff.payroll_group_id,
      cutoff_code: cutoff.cutoff_code,
      cutoff_half: cutoff.cutoff_half ?? '',
      period_start: cutoff.period_start,
      period_end: cutoff.period_end,
      pay_date: cutoff.pay_date,
      attendance_deadline: toLocalDateTime(cutoff.attendance_deadline),
      employee_filing_deadline: toLocalDateTime(cutoff.employee_filing_deadline ?? null),
      status: cutoff.status,
      calculation_version: cutoff.calculation_version ?? '',
      export_batch_id: cutoff.export_batch_id ?? '',
      is_active: cutoff.is_active,
    })
    setError('')
    setSuccess('')
  }

  async function showResults(cutoff: PayrollCutoff) {
    setError('')
    setSuccess('')
    setResultsCutoff(cutoff)
    setResults([])
    setResultsLoading(true)
    try {
      setResults(await fetchPayrollCutoffResults(cutoff.id))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not load payroll cutoff results.')
    } finally {
      setResultsLoading(false)
    }
  }

  async function calculateResults(cutoff: PayrollCutoff) {
    setError('')
    setSuccess('')
    setCalculatingCutoffId(cutoff.id)
    setResultsCutoff(cutoff)
    setResultsLoading(true)
    try {
      const calculatedResults = await calculatePayrollCutoff(cutoff.id)
      setResults(calculatedResults)
      setSuccess(`Calculated payroll totals for ${calculatedResults.length} employee${calculatedResults.length === 1 ? '' : 's'}.`)
      const groupedCutoffs = await Promise.all(groups.map((group) => fetchPayrollCutoffs(group.id)))
      setCutoffs(groupedCutoffs.flat())
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not calculate payroll cutoff results.')
    } finally {
      setCalculatingCutoffId(null)
      setResultsLoading(false)
    }
  }

  function downloadResults() {
    if (!resultsCutoff || resultsLoading || results.length === 0) return
    setError('')
    setSuccess('')
    try {
      const contents = payrollCutoffResultsCsv(
        resultsCutoff,
        groupLabel(resultsCutoff.payroll_group_id, groups),
        results,
      )
      const url = URL.createObjectURL(new Blob([contents], { type: 'text/csv;charset=utf-8' }))
      try {
        const link = document.createElement('a')
        link.href = url
        link.download = payrollCutoffResultsFilename(
          resultsCutoff.cutoff_code,
          resultsCutoff.period_start,
          resultsCutoff.period_end,
        )
        document.body.appendChild(link)
        link.click()
        link.remove()
      } finally {
        window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      }
      setSuccess('Payroll time results downloaded as CSV. This file contains confidential employee information; store it securely.')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not download payroll cutoff results.')
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setSuccess('')
    setSaving(true)
    const payload: PayrollCutoffPayload = {
      payroll_group_id: form.payroll_group_id,
      cutoff_code: form.cutoff_code.trim(),
      cutoff_half: form.cutoff_half || null,
      period_start: form.period_start,
      period_end: form.period_end,
      pay_date: form.pay_date,
      attendance_deadline: toUtcDateTime(form.attendance_deadline),
      employee_filing_deadline: toUtcDateTime(form.employee_filing_deadline),
      status: form.status.trim(),
      calculation_version: form.calculation_version.trim() || null,
      export_batch_id: form.export_batch_id.trim() || null,
      is_active: form.is_active,
    }

    try {
      if (editing) await updatePayrollCutoff(editing.id, payload)
      else if (form.payroll_group_id === ALL_GROUPS_VALUE) {
        if (!companyId) throw new Error('Select a company before creating cutoffs for all groups.')
        const { payroll_group_id: _payrollGroupId, ...groupPayload } = payload
        await createPayrollCutoffsForCompany(companyId, groupPayload)
      } else {
        await createPayrollCutoff(payload)
      }
      const groupedCutoffs = await Promise.all(groups.map((group) => fetchPayrollCutoffs(group.id)))
      setCutoffs(groupedCutoffs.flat())
      resetForm()
      setSuccess(
        editing
          ? 'Payroll cutoff updated.'
          : form.payroll_group_id === ALL_GROUPS_VALUE
            ? `Payroll cutoff created for ${activeGroups.length} active payroll groups.`
            : 'Payroll cutoff created.',
      )
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save the payroll cutoff.')
    } finally {
      setSaving(false)
    }
  }

  const activeGroups = groups.filter((group) => group.is_active && group.status === 'ACTIVE')
  const normalizedSearch = search.trim().toLowerCase()
  const filteredCutoffs = normalizedSearch
    ? cutoffs.filter((cutoff) => [
      cutoff.cutoff_code,
      cutoff.cutoff_half,
      groupLabel(cutoff.payroll_group_id, groups),
      cutoff.period_start,
      cutoff.period_end,
      cutoff.pay_date,
      cutoff.status,
      cutoff.calculation_version,
    ].some((value) => String(value ?? '').toLowerCase().includes(normalizedSearch)))
    : cutoffs
  const visibleCutoffs = [...filteredCutoffs].sort((left, right) => {
    const sortValues: Record<CutoffSortKey, [string | number, string | number]> = {
      cutoff: [left.cutoff_code, right.cutoff_code],
      period: [`${left.period_start} ${left.period_end}`, `${right.period_start} ${right.period_end}`],
      payDate: [left.pay_date, right.pay_date],
      deadlines: [
        left.attendance_deadline ?? '',
        right.attendance_deadline ?? '',
      ],
      status: [`${left.status} ${left.is_active} ${left.locked_at ?? ''}`, `${right.status} ${right.is_active} ${right.locked_at ?? ''}`],
      calculation: [`${left.calculation_version ?? ''} ${left.export_batch_id ?? ''}`, `${right.calculation_version ?? ''} ${right.export_batch_id ?? ''}`],
    }
    let [leftValue, rightValue] = sortValues[sortKey]
    if (sortKey === 'cutoff') {
      leftValue = `${left.cutoff_code} ${groupLabel(left.payroll_group_id, groups)}`
      rightValue = `${right.cutoff_code} ${groupLabel(right.payroll_group_id, groups)}`
    }
    const comparison = typeof leftValue === 'number' && typeof rightValue === 'number'
      ? leftValue - rightValue
      : String(leftValue).localeCompare(String(rightValue), undefined, { numeric: true })
    return sortDirection === 'asc' ? comparison : -comparison
  })

  function changeSort(key: CutoffSortKey) {
    if (sortKey === key) {
      setSortDirection((direction) => direction === 'asc' ? 'desc' : 'asc')
    } else {
      setSortKey(key)
      setSortDirection('asc')
    }
  }

  function sortHeader(label: string, key: CutoffSortKey) {
    const active = sortKey === key
    const direction = active ? sortDirection : null
    return (
      <button
        type="button"
        onClick={() => changeSort(key)}
        aria-label={`Sort by ${label}${direction ? `, ${direction === 'asc' ? 'ascending' : 'descending'}` : ''}`}
        className="inline-flex items-center gap-1.5 text-left hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500"
      >
        {label}
        {!active
          ? <ChevronsUpDown className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
          : direction === 'asc'
            ? <ArrowUp className="h-3.5 w-3.5 text-indigo-600" aria-hidden="true" />
            : <ArrowDown className="h-3.5 w-3.5 text-indigo-600" aria-hidden="true" />}
      </button>
    )
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <TopNav employeeName={employeeName} activeView="payroll-cutoffs" onNavigate={onNavigate} onSignOut={logout} />
      <main className="w-full space-y-3 px-4 py-6 sm:px-6 lg:px-8">
        {!isFormOpen && <div className="flex items-center gap-2"><p className="text-xs text-slate-500">Schedule payroll periods, pay dates, and review deadlines by payroll group.</p><HelpLink section="10.2" onNavigate={onNavigate} /><HelpLink section="14" onNavigate={onNavigate} /></div>}

        {error && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</p>}
        {!isFormOpen && success && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{success}</p>}

        {isFormOpen && <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-lg font-bold text-slate-900">{editing ? 'Edit cutoff' : 'Add cutoff'}</h2>
          </div>
          <form onSubmit={submit} className="grid gap-4 md:grid-cols-3">
            <label className="text-sm font-semibold text-slate-700">Payroll group
              <select className={inputClass} required value={form.payroll_group_id} onChange={(event) => setField('payroll_group_id', event.target.value)}>
                <option value="">Select payroll group</option>
                {!editing && <option value={ALL_GROUPS_VALUE}>All Groups</option>}
                {(editing ? groups : activeGroups).map((group) => (
                  <option key={group.id} value={group.id}>{group.payroll_group_code} — {group.payroll_group_name}</option>
                ))}
              </select>
              {form.payroll_group_id === ALL_GROUPS_VALUE && !editing && (
                <span className="mt-1 block text-xs font-normal text-slate-500">
                  Creates a separate matching cutoff for every active group in this company.
                </span>
              )}
            </label>
            <label className="text-sm font-semibold text-slate-700">Cutoff code
              <input className={inputClass} maxLength={50} required value={form.cutoff_code} onChange={(event) => setField('cutoff_code', event.target.value)} />
              <span className="mt-1 block text-xs font-normal text-slate-500">
                {editing ? 'Editable cutoff identifier.' : 'Generated from the payroll group and period; you can edit it.'}
              </span>
            </label>
            <label className="text-sm font-semibold text-slate-700">Cutoff half
              <select className={inputClass} value={form.cutoff_half} onChange={(event) => setField('cutoff_half', event.target.value as CutoffForm['cutoff_half'])}>
                <option value="">Not designated</option>
                <option value="FIRST_HALF">First cutoff</option>
                <option value="SECOND_HALF">Second cutoff</option>
              </select>
              <span className="mt-1 block text-xs font-normal text-slate-500">Set this explicitly for First-half or Second-half recurring benefits, deductions, and loans. Dates may cross months.</span>
            </label>
            <label className="text-sm font-semibold text-slate-700">Status
              <input className={inputClass} maxLength={30} required value={form.status} onChange={(event) => setField('status', event.target.value)} />
            </label>
            <label className="text-sm font-semibold text-slate-700">Period start
              <input className={inputClass} type="date" required value={form.period_start} onChange={(event) => setField('period_start', event.target.value)} />
            </label>
            <label className="text-sm font-semibold text-slate-700">Period end
              <input className={inputClass} type="date" min={form.period_start} required value={form.period_end} onChange={(event) => setField('period_end', event.target.value)} />
            </label>
            <label className="text-sm font-semibold text-slate-700">Pay date
              <input className={inputClass} type="date" required value={form.pay_date} onChange={(event) => setField('pay_date', event.target.value)} />
            </label>
            <label className="text-sm font-semibold text-slate-700">Employee filing deadline (optional)
              <input className={inputClass} type="datetime-local" max={form.attendance_deadline || undefined} value={form.employee_filing_deadline} onChange={(event) => setField('employee_filing_deadline', event.target.value)} />
              <span className="mt-1 block text-xs font-normal text-slate-500">Enter in your browser&apos;s local time. Employees must finish filing and editing requests by this time. If blank, the approval deadline also applies to filing.</span>
            </label>
            <label className="text-sm font-semibold text-slate-700">Approval deadline (Attendance deadline)
              <input className={inputClass} type="datetime-local" required={Boolean(form.employee_filing_deadline)} min={form.employee_filing_deadline || undefined} value={form.attendance_deadline} onChange={(event) => setField('attendance_deadline', event.target.value)} />
              <span className="mt-1 block text-xs font-normal text-slate-500">Assigned approvers must finish approvals by this time. HR can then finalize attendance and approve payroll. Finalizing or locking closes both stages.</span>
            </label>
            <label className="text-sm font-semibold text-slate-700">Calculation version (optional)
              <input className={inputClass} maxLength={50} value={form.calculation_version} onChange={(event) => setField('calculation_version', event.target.value)} />
            </label>
            <label className="text-sm font-semibold text-slate-700">Export batch ID (optional)
              <input className={inputClass} type="text" placeholder="UUID" value={form.export_batch_id} onChange={(event) => setField('export_batch_id', event.target.value)} />
            </label>
            <label className="flex items-center gap-2 self-end pb-2 text-sm font-semibold text-slate-700">
              <input type="checkbox" checked={form.is_active} onChange={(event) => setField('is_active', event.target.checked)} />
              Active
            </label>
            <div className="flex justify-end gap-2 md:col-span-3">
              <button type="button" onClick={resetForm} className="rounded-md border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50">Cancel</button>
              <button type="submit" disabled={saving || loading || groups.length === 0} className="inline-flex items-center gap-2 rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-60">
                <Plus className="h-4 w-4" aria-hidden="true" />
                {saving ? 'Saving…' : editing ? 'Save changes' : 'Add cutoff'}
              </button>
            </div>
          </form>
        </section>}

        {!isFormOpen && <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="flex flex-col gap-3 border-b border-slate-200 bg-slate-100 px-4 py-2.5 sm:flex-row sm:items-center sm:justify-between sm:px-5">
            <label className="relative block w-full sm:max-w-sm">
              <span className="sr-only">Search payroll cutoffs</span>
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search payroll cutoffs" className="w-full rounded-md border border-slate-300 bg-white py-1.5 pl-9 pr-3 text-sm text-slate-900 shadow-sm outline-none placeholder:text-slate-400 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100" />
            </label>
            <div className="flex flex-wrap items-center gap-2 sm:justify-end">
              {!isFormOpen && <button type="button" onClick={() => { resetForm(); setIsFormOpen(true) }} disabled={loading || activeGroups.length === 0} className="inline-flex items-center gap-2 whitespace-nowrap rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-60"><Plus className="h-4 w-4" /> New cutoff</button>}
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-slate-50 text-xs uppercase text-slate-500">
                <tr>
                  <th scope="col" aria-sort={sortKey === 'cutoff' ? (sortDirection === 'asc' ? 'ascending' : 'descending') : 'none'} className="px-4 py-3">{sortHeader('Cutoff / Group', 'cutoff')}</th>
                  <th scope="col" aria-sort={sortKey === 'period' ? (sortDirection === 'asc' ? 'ascending' : 'descending') : 'none'} className="px-4 py-3">{sortHeader('Period', 'period')}</th>
                  <th scope="col" aria-sort={sortKey === 'payDate' ? (sortDirection === 'asc' ? 'ascending' : 'descending') : 'none'} className="px-4 py-3">{sortHeader('Pay date', 'payDate')}</th>
                  <th scope="col" aria-sort={sortKey === 'deadlines' ? (sortDirection === 'asc' ? 'ascending' : 'descending') : 'none'} className="px-4 py-3">{sortHeader('Attendance deadline', 'deadlines')}</th>
                  <th scope="col" aria-sort={sortKey === 'status' ? (sortDirection === 'asc' ? 'ascending' : 'descending') : 'none'} className="px-4 py-3">{sortHeader('Status / lock', 'status')}</th>
                  <th scope="col" aria-sort={sortKey === 'calculation' ? (sortDirection === 'asc' ? 'ascending' : 'descending') : 'none'} className="px-4 py-3">{sortHeader('Calculation', 'calculation')}</th>
                  <th className="px-4 py-3"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {loading && <tr><td colSpan={7} className="px-4 py-5 text-slate-500">Loading cutoffs…</td></tr>}
                {!loading && visibleCutoffs.length === 0 && <tr><td colSpan={7} className="px-4 py-5 text-slate-500">{normalizedSearch ? 'No cutoffs match your search.' : 'No cutoffs configured.'}</td></tr>}
                {visibleCutoffs.map((cutoff) => (
                  <tr key={cutoff.id} className={editing?.id === cutoff.id ? 'bg-indigo-50' : ''}>
                    <td className="px-4 py-3">
                      <p className="font-semibold text-slate-900">{cutoff.cutoff_code}</p>
                      <p className="text-xs text-slate-500">{groupLabel(cutoff.payroll_group_id, groups)}</p>
                      <p className="text-xs font-semibold text-indigo-700">
                        {cutoff.cutoff_half === 'FIRST_HALF'
                          ? 'First cutoff'
                          : cutoff.cutoff_half === 'SECOND_HALF'
                            ? 'Second cutoff'
                            : 'Half not designated'}
                      </p>
                    </td>
                    <td className="px-4 py-3">{formatDate(cutoff.period_start)} → {formatDate(cutoff.period_end)}</td>
                    <td className="px-4 py-3">{formatDate(cutoff.pay_date)}</td>
                    <td className="px-4 py-3 text-xs">
                      <p>Filing: {deadlineText(cutoff.employee_filing_deadline ?? cutoff.attendance_deadline)}</p>
                      <p>Approval: {deadlineText(cutoff.attendance_deadline)}</p>
                    </td>
                    <td className="px-4 py-3">
                      <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-bold ${
                        cutoff.is_active && cutoff.status === 'ACTIVE'
                          ? 'bg-emerald-50 text-emerald-700'
                          : 'bg-slate-100 text-slate-600'
                      }`}>
                        {cutoff.status}{!cutoff.is_active ? ' · INACTIVE' : ''}
                      </span>
                      {cutoff.attendance_finalized_at && <p className="text-xs text-emerald-700">Attendance finalized {deadlineText(cutoff.attendance_finalized_at)}</p>}
                      {cutoff.locked_at && <p className="text-xs text-amber-700">Payroll locked {deadlineText(cutoff.locked_at)}</p>}
                    </td>
                    <td className="px-4 py-3 text-xs">
                      <p>{cutoff.calculation_version ?? '—'}</p>
                      {cutoff.export_batch_id && <p className="text-slate-500">Exported</p>}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="inline-flex flex-wrap justify-end gap-1">
                        <button
                          type="button"
                          onClick={() => void showResults(cutoff)}
                          disabled={resultsLoading || calculatingCutoffId !== null}
                          aria-label={`View results for ${cutoff.cutoff_code}`}
                          className="inline-flex items-center gap-1 rounded-md px-2 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100 disabled:opacity-50"
                        >
                          <Eye className="h-4 w-4" aria-hidden="true" /> Results
                        </button>
                        <button
                          type="button"
                          onClick={() => void calculateResults(cutoff)}
                          disabled={!cutoff.is_active || Boolean(cutoff.locked_at) || cutoff.status.toUpperCase() === 'LOCKED' || Boolean(cutoff.attendance_finalized_at) || calculatingCutoffId !== null || resultsLoading}
                          aria-label={`${cutoff.calculation_version ? 'Recalculate' : 'Calculate'} ${cutoff.cutoff_code}`}
                          title={cutoff.attendance_finalized_at ? 'Attendance is finalized and cannot be recalculated' : cutoff.locked_at || cutoff.status.toUpperCase() === 'LOCKED' ? 'Locked cutoffs cannot be recalculated' : undefined}
                          className="inline-flex items-center gap-1 rounded-md px-2 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-50 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          <Calculator className="h-4 w-4" aria-hidden="true" />
                          {calculatingCutoffId === cutoff.id ? 'Calculating…' : cutoff.calculation_version ? 'Recalculate' : 'Calculate'}
                        </button>
                        <button
                          type="button"
                          onClick={() => beginEdit(cutoff)}
                          disabled={Boolean(cutoff.locked_at) || cutoff.status.toUpperCase() === 'LOCKED' || Boolean(cutoff.attendance_finalized_at)}
                          title={
                            cutoff.attendance_finalized_at
                              ? 'Cutoffs with finalized attendance cannot be edited.'
                              : cutoff.locked_at || cutoff.status.toUpperCase() === 'LOCKED'
                                ? 'Locked cutoffs cannot be edited.'
                                : undefined
                          }
                          aria-label={`Edit ${cutoff.cutoff_code}`}
                          className="rounded-md p-2 text-slate-500 hover:bg-indigo-50 hover:text-indigo-700 disabled:cursor-not-allowed disabled:opacity-40"
                        >
                          <Pencil className="h-4 w-4" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>}
        {resultsCutoff && !isFormOpen && (
          <section aria-labelledby="payroll-cutoff-results-heading" className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
            <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 bg-slate-50 px-4 py-3 sm:px-5">
              <div>
                <h2 id="payroll-cutoff-results-heading" className="text-lg font-bold text-slate-900">
                  Results · {resultsCutoff.cutoff_code}
                </h2>
                <p className="text-sm text-slate-500">
                  {groupLabel(resultsCutoff.payroll_group_id, groups)} · {formatDate(resultsCutoff.period_start)} → {formatDate(resultsCutoff.period_end)}
                </p>
                <p className="mt-1 text-xs text-slate-500">Time totals only; no monetary payroll amounts are calculated.</p>
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={downloadResults}
                  disabled={resultsLoading || results.length === 0}
                  title="CSV contains confidential employee time results."
                  className="inline-flex items-center gap-1.5 rounded-md border border-indigo-200 bg-white px-3 py-1.5 text-sm font-semibold text-indigo-700 hover:bg-indigo-50 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <Download className="h-4 w-4" aria-hidden="true" />
                  Download CSV
                </button>
                <button type="button" onClick={() => { setResultsCutoff(null); setResults([]) }} className="rounded-md border border-slate-300 px-3 py-1.5 text-sm font-semibold text-slate-700 hover:bg-white">
                  Close results
                </button>
              </div>
            </div>
            {resultsLoading ? (
              <p role="status" className="px-5 py-6 text-sm text-slate-500">
                {calculatingCutoffId === resultsCutoff.id ? 'Calculating cutoff totals…' : 'Loading saved results…'}
              </p>
            ) : results.length === 0 ? (
              <p className="px-5 py-6 text-sm text-slate-500">No saved results for this cutoff yet. Choose Calculate to create them.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-[2150px] w-full text-left text-xs">
                  <thead className="bg-slate-50 text-[10px] uppercase text-slate-500">
                    <tr>
                      <th className="px-3 py-3">Employee</th>
                      <th className="px-3 py-3">Scheduled days</th>
                      <th className="px-3 py-3">Paid days</th>
                      <th className="px-3 py-3">Regular (hours)</th>
                      <th className="px-3 py-3">Late (hours)</th>
                      <th className="px-3 py-3">Undertime (hours)</th>
                      <th className="px-3 py-3">Absence (hours)</th>
                      <th className="px-3 py-3">Paid leave (hours)</th>
                      <th className="px-3 py-3">Unpaid leave (hours)</th>
                      <th className="px-3 py-3">Ordinary OT (hours)</th>
                      <th className="px-3 py-3">Rest day (hours)</th>
                      <th className="px-3 py-3">Rest day OT (hours)</th>
                      <th className="px-3 py-3">Special day (hours)</th>
                      <th className="px-3 py-3">Special day OT (hours)</th>
                      <th className="px-3 py-3">Holiday (hours)</th>
                      <th className="px-3 py-3">Holiday OT (hours)</th>
                      <th className="px-3 py-3">Regular holiday rest (hours)</th>
                      <th className="px-3 py-3">Regular holiday rest OT (hours)</th>
                      <th className="px-3 py-3">Double holiday rest (hours)</th>
                      <th className="px-3 py-3">Double holiday rest OT (hours)</th>
                      <th className="px-3 py-3">Special holiday rest (hours)</th>
                      <th className="px-3 py-3">Special holiday rest OT (hours)</th>
                      <th className="px-3 py-3">Night regular (hours)</th>
                      <th className="px-3 py-3">Night OT (hours)</th>
                      <th className="px-3 py-3">Official business (hours)</th>
                      <th className="px-3 py-3">Incentive excused (hours)</th>
                      <th className="px-3 py-3">Exceptions</th>
                      <th className="px-3 py-3">Payroll</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {results.map((result) => (
                      <tr key={result.id}>
                        <td className="whitespace-nowrap px-3 py-3">
                          <p className="font-medium text-slate-800">{result.employee_name || 'Employee name unavailable'}</p>
                          <p className="text-slate-500">{result.employee_code || 'Employee code unavailable'}</p>
                        </td>
                        <td className="px-3 py-3">{result.scheduled_days.toLocaleString()}</td>
                        <td className="px-3 py-3">{result.paid_days.toLocaleString()}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.regular_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.late_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.undertime_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.absence_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.paid_leave_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.unpaid_leave_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.ordinary_ot_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.rest_day_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.rest_day_ot_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.special_day_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.special_day_ot_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.holiday_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.holiday_ot_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.holiday_rest_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.holiday_rest_ot_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.double_holiday_rest_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.double_holiday_rest_ot_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.special_rest_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.special_rest_ot_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.night_regular_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.night_ot_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.official_business_minutes)}</td>
                        <td className="px-3 py-3">{formatMinutesAsHours(result.incentive_waived_minutes ?? 0)}</td>
                        <td className="px-3 py-3">{result.exception_count}</td>
                        <td className="px-3 py-3">{result.payroll_status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}
      </main>
    </div>
  )
}

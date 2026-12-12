import { useEffect, useMemo, useRef, useState } from 'react'
import TopNav from '../components/dashboard/TopNav'
import type { NavView } from '../components/dashboard/TopNav'
import { useLogout } from '../hooks/useLogout'
import { getSelectedDashboardRoleCode } from '../types/role'
import {
  fetchAnnualTaxCertificateEmployers,
  fetchAnnualTaxCertificates,
  savePriorEmployerDeclaration,
  type AnnualTaxCertificateEmployee,
  type AnnualTaxCertificateEmployerOption,
  type AnnualTaxCertificateReport,
  type PriorEmployerDeclaration,
  type TaxCertificateDashboardRole,
} from '../lib/taxCertificateReportApi'

const EMPTY_PRIOR_EMPLOYER: PriorEmployerDeclaration = {
  has_prior_employer: false,
  employer_name: '',
  employer_tin: '',
  employer_address: '',
  taxable_compensation: '0',
  non_taxable_compensation: '0',
  tax_withheld: '0',
}

function PriorEmployerEditor({
  employee,
  taxYear,
  onSaved,
}: {
  employee: AnnualTaxCertificateEmployee
  taxYear: number
  onSaved: () => void
}) {
  const [form, setForm] = useState<PriorEmployerDeclaration>(() => ({
    ...EMPTY_PRIOR_EMPLOYER,
    ...employee.prior_employer,
  }))
  const [isSaving, setIsSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)

  function update<K extends keyof PriorEmployerDeclaration>(key: K, value: PriorEmployerDeclaration[K]) {
    setForm((current) => ({ ...current, [key]: value }))
  }

  async function save() {
    setIsSaving(true)
    setSaveError(null)
    try {
      await savePriorEmployerDeclaration(employee.employee_id, taxYear, form)
      onSaved()
    } catch (error: unknown) {
      setSaveError(error instanceof Error ? error.message : 'Could not save prior-employer details.')
    } finally {
      setIsSaving(false)
    }
  }

  const inputClass = 'mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm'
  return (
    <form
      className="mt-5 rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm print:hidden"
      onSubmit={(event) => {
        event.preventDefault()
        void save()
      }}
    >
      <p className="font-semibold text-slate-800">Prior employer for {taxYear} (HR Admin)</p>
      <p className="mt-1 text-xs text-slate-600">
        Required because this employee was hired during the tax year.
      </p>
      <fieldset className="mt-3 flex gap-4">
        <label className="flex items-center gap-2">
          <input
            type="radio"
            checked={!form.has_prior_employer}
            onChange={() => update('has_prior_employer', false)}
          />
          No prior employer this year
        </label>
        <label className="flex items-center gap-2">
          <input
            type="radio"
            checked={form.has_prior_employer}
            onChange={() => update('has_prior_employer', true)}
          />
          Had a prior employer
        </label>
      </fieldset>
      {form.has_prior_employer && (
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <label className="sm:col-span-2">Employer name
            <input required maxLength={255} className={inputClass} value={form.employer_name ?? ''} onChange={(e) => update('employer_name', e.target.value)} />
          </label>
          <label>Employer TIN
            <input required maxLength={32} className={inputClass} value={form.employer_tin ?? ''} onChange={(e) => update('employer_tin', e.target.value)} />
          </label>
          <label>Employer address
            <input className={inputClass} value={form.employer_address ?? ''} onChange={(e) => update('employer_address', e.target.value)} />
          </label>
          <label>Taxable compensation
            <input type="number" min={0} step="0.01" required className={inputClass} value={form.taxable_compensation} onChange={(e) => update('taxable_compensation', e.target.value)} />
          </label>
          <label>Non-taxable compensation
            <input type="number" min={0} step="0.01" required className={inputClass} value={form.non_taxable_compensation} onChange={(e) => update('non_taxable_compensation', e.target.value)} />
          </label>
          <label>Tax withheld
            <input type="number" min={0} step="0.01" required className={inputClass} value={form.tax_withheld} onChange={(e) => update('tax_withheld', e.target.value)} />
          </label>
        </div>
      )}
      {saveError && <p role="alert" className="mt-3 text-red-700">{saveError}</p>}
      <button
        type="submit"
        disabled={isSaving}
        className="mt-3 rounded-lg bg-blue-700 px-4 py-2 font-semibold text-white hover:bg-blue-800 disabled:opacity-60"
      >
        {isSaving ? 'Saving?' : 'Save prior-employer details'}
      </button>
    </form>
  )
}

interface Props {
  employeeName: string
  onNavigate?: (view: NavView) => void
  onLoggedOut?: () => void
}

function formatCurrency(value: number | string): string {
  return new Intl.NumberFormat('en-PH', {
    style: 'currency',
    currency: 'PHP',
  }).format(Number(value))
}

function reportDashboardRole(value: string): TaxCertificateDashboardRole | null {
  const roleCode = value.trim().toUpperCase()
  return roleCode === 'HR_ADMIN' || roleCode === 'EMPLOYEE' ? roleCode : null
}

function AnnualTaxCertificatesReport({ employeeName, onNavigate, onLoggedOut }: Props) {
  const { logout } = useLogout({ onLoggedOut })
  const currentYear = new Date().getFullYear()
  const [employerOptions, setEmployerOptions] = useState<{
    scope: string
    items: AnnualTaxCertificateEmployerOption[]
  }>({ scope: '', items: [] })
  const [companyId, setCompanyId] = useState('')
  const [taxYear, setTaxYear] = useState(currentYear)
  const [dashboardRoleCode, setDashboardRoleCode] = useState(getSelectedDashboardRoleCode)
  const [report, setReport] = useState<AnnualTaxCertificateReport | null>(null)
  const [selectedEmployeeId, setSelectedEmployeeId] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const reportRequestVersion = useRef(0)
  const selectedEmployee = useMemo(
    () => report?.employees.find((employee) => employee.employee_id === selectedEmployeeId) ?? null,
    [report, selectedEmployeeId],
  )
  const employeeMode = dashboardRoleCode.trim().toUpperCase() === 'EMPLOYEE'
  const reportRoleCode = reportDashboardRole(dashboardRoleCode)
  const employerScope = `${dashboardRoleCode.trim().toUpperCase()}:${taxYear}`
  const companies = employerOptions.scope === employerScope ? employerOptions.items : []
  const selectedCompanyId = companies.some((company) => company.id === companyId) ? companyId : ''

  useEffect(() => {
    const updateDashboardRole = () => {
      reportRequestVersion.current += 1
      setDashboardRoleCode(getSelectedDashboardRoleCode())
      setReport(null)
      setSelectedEmployeeId('')
      setIsLoading(false)
      setError(null)
    }
    window.addEventListener('dashboard-role-change', updateDashboardRole)
    return () => window.removeEventListener('dashboard-role-change', updateDashboardRole)
  }, [])

  useEffect(() => {
    let active = true
    const roleCode = reportDashboardRole(dashboardRoleCode)
    reportRequestVersion.current += 1
    if (!roleCode) {
      return () => {
        active = false
      }
    }
    fetchAnnualTaxCertificateEmployers(taxYear, roleCode)
      .then((items) => {
        if (!active) return
        setEmployerOptions({ scope: employerScope, items })
        setCompanyId(items[0]?.id ?? '')
      })
      .catch((loadError: unknown) => {
        if (active) {
          setError(loadError instanceof Error ? loadError.message : 'Could not load companies.')
        }
      })
    return () => {
      active = false
    }
  }, [dashboardRoleCode, employerScope, taxYear])

  async function runReport() {
    if (!selectedCompanyId) return
    const roleCode = reportRoleCode
    if (!roleCode) {
      setError('Select HR_ADMIN or EMPLOYEE mode to access annual tax certificates.')
      return
    }
    const requestVersion = ++reportRequestVersion.current
    setIsLoading(true)
    setError(null)
    setReport(null)
    setSelectedEmployeeId('')
    try {
      const result = await fetchAnnualTaxCertificates(
        selectedCompanyId,
        taxYear,
        roleCode,
      )
      if (requestVersion !== reportRequestVersion.current) return
      setReport(result)
      setSelectedEmployeeId(result.employees[0]?.employee_id ?? '')
    } catch (loadError: unknown) {
      if (requestVersion === reportRequestVersion.current) {
        setError(loadError instanceof Error ? loadError.message : 'Could not load the annual tax certificate report.')
      }
    } finally {
      if (requestVersion === reportRequestVersion.current) setIsLoading(false)
    }
  }

  function printDraft(employee: AnnualTaxCertificateEmployee) {
    if (employee.missing_fields.length > 0) return
    window.print()
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <style>{`
        @media print {
          body * { visibility: hidden !important; }
          .tax-certificate-print, .tax-certificate-print * { visibility: visible !important; }
          .tax-certificate-print { position: absolute; inset: 0; width: 100%; padding: 24px; color: #111827; }
          .tax-certificate-print h1 { font-size: 20px; font-weight: 700; }
          .tax-certificate-print h2 { margin-top: 20px; font-size: 14px; font-weight: 700; }
          .tax-certificate-print .draft-warning { border: 1px solid #991b1b; padding: 8px; margin: 12px 0; }
          .tax-certificate-print dl { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
          .tax-certificate-print dt { font-weight: 600; }
          .tax-certificate-print dd { margin: 0; text-align: right; }
        }
      `}</style>
      <div className="print:hidden">
        <TopNav
          employeeName={employeeName}
          activeView="annual-tax-certificates"
          onNavigate={onNavigate}
          onSignOut={logout}
        />
      </div>
      <main className="w-full px-4 py-8 sm:px-6 lg:px-8">
        <header className="mb-6 print:hidden">
          <h1 className="text-2xl font-bold text-slate-900">
            {employeeMode ? 'My Annual Tax Certificate (BIR Form 2316)' : 'Annual Tax Certificates (BIR Form 2316)'}
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            {employeeMode
              ? 'Review and print only your own tax-year certificate.'
              : 'Review tax-year payroll totals and print an individual draft for employees with complete source data.'}
          </p>
        </header>

        <form
          className="mb-6 grid gap-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:grid-cols-2 lg:grid-cols-[1fr_180px_auto] print:hidden"
          onSubmit={(event) => {
            event.preventDefault()
            void runReport()
          }}
        >
          <label className="text-sm font-medium text-slate-700">
            {employeeMode ? 'Your employer' : 'Employer'}
            <select
              required
              value={selectedCompanyId}
              onChange={(event) => {
                reportRequestVersion.current += 1
                setReport(null)
                setSelectedEmployeeId('')
                setIsLoading(false)
                setCompanyId(event.target.value)
              }}
              className="mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2"
            >
              {companies.map((company) => (
                <option key={company.id} value={company.id}>{company.legal_name}</option>
              ))}
            </select>
          </label>
          <label className="text-sm font-medium text-slate-700">
            Tax year
            <input
              type="number"
              required
              min={1900}
              max={9999}
              value={taxYear}
              onChange={(event) => {
                reportRequestVersion.current += 1
                setReport(null)
                setSelectedEmployeeId('')
                setIsLoading(false)
                setTaxYear(Number(event.target.value))
              }}
              className="mt-1 block w-full rounded-lg border border-slate-300 px-3 py-2"
            />
          </label>
          <button
            type="submit"
          disabled={!selectedCompanyId || isLoading}
            className="self-end rounded-lg bg-blue-700 px-5 py-2.5 text-sm font-semibold text-white hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {isLoading ? 'Loading…' : 'Run report'}
          </button>
        </form>

        {error && (
          <div role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
            {error}
          </div>
        )}
        {report && (
          <>
            <div className="mb-4 rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950 print:hidden">
              <strong>Draft only.</strong> This payroll-derived printout is not a reproduction of the official BIR Form 2316 or a filing.
              Review it against the current BIR form and resolve every missing-data warning before printing.
            </div>
            {report.employees.length === 0 ? (
              <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-600">
                No employees were assigned to this employer during {report.tax_year}.
              </div>
            ) : (
              <div className="grid gap-6 lg:grid-cols-[minmax(0,1.3fr)_minmax(320px,0.7fr)]">
                <section className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm print:hidden">
                  <table className="w-full min-w-[760px] border-collapse text-left text-sm">
                    <thead className="bg-slate-100 text-xs uppercase tracking-wide text-slate-600">
                      <tr>
                        <th className="px-3 py-3">Employee</th>
                        <th className="px-3 py-3">Taxable compensation</th>
                        <th className="px-3 py-3">Tax withheld</th>
                        <th className="px-3 py-3">Data checks</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 text-slate-700">
                      {report.employees.map((employee) => (
                        <tr
                          key={employee.employee_id}
                          aria-selected={employee.employee_id === selectedEmployeeId}
                          className={`align-top hover:bg-slate-50 ${employee.employee_id === selectedEmployeeId ? 'bg-blue-50' : ''}`}
                        >
                          <th scope="row" className="px-3 py-3 text-left">
                            <button
                              type="button"
                              aria-pressed={employee.employee_id === selectedEmployeeId}
                              onClick={() => setSelectedEmployeeId(employee.employee_id)}
                              className="text-left"
                            >
                              <span className="block font-semibold text-slate-900">{employee.employee_name}</span>
                              <span className="block text-xs text-slate-500">{employee.employee_no}</span>
                            </button>
                          </th>
                          <td className="px-3 py-3">{formatCurrency(employee.taxable_compensation)}</td>
                          <td className="px-3 py-3">{formatCurrency(employee.tax_withheld)}</td>
                          <td className="px-3 py-3">
                            {employee.missing_fields.length === 0
                              ? <span className="font-semibold text-emerald-700">Ready for review</span>
                              : <span className="font-semibold text-amber-800">{employee.missing_fields.length} issue(s)</span>}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </section>

                {selectedEmployee && (
                  <section className="tax-certificate-print rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                    <h1 className="text-xl font-bold text-slate-900">BIR Form 2316 Supporting Summary — Draft</h1>
                    <p className="mt-1 text-sm text-slate-600">Tax year {report.tax_year} · {report.employer.legal_name}</p>
                    <p className="draft-warning mt-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm font-semibold text-red-900">
                      DRAFT — Supporting summary only, not the official BIR form. Verify all amounts and disclosures before use.
                    </p>
                    <h2 className="mt-5 text-sm font-bold text-slate-800">Employee and employer</h2>
                    <dl className="mt-2 grid grid-cols-2 gap-2 text-sm">
                      <dt>Employee</dt><dd className="text-right">{selectedEmployee.employee_name}</dd>
                      <dt>Employee no.</dt><dd className="text-right">{selectedEmployee.employee_no}</dd>
                      <dt>Employee TIN</dt><dd className="text-right">{selectedEmployee.tin_no || '—'}</dd>
                      <dt>Date of birth</dt><dd className="text-right">{selectedEmployee.birth_date || '—'}</dd>
                      <dt>Employee address</dt><dd className="text-right">{selectedEmployee.address || '—'}</dd>
                      <dt>Employer TIN</dt><dd className="text-right">{report.employer.tax_id || '—'}</dd>
                      <dt>Employer address</dt><dd className="text-right">{report.employer.address || '—'}</dd>
                    </dl>
                    <h2 className="mt-5 text-sm font-bold text-slate-800">Payroll-derived annual amounts</h2>
                    <dl className="mt-2 grid grid-cols-2 gap-2 text-sm">
                      <dt>Gross compensation</dt><dd className="text-right">{formatCurrency(selectedEmployee.gross_compensation)}</dd>
                      <dt>Taxable compensation</dt><dd className="text-right">{formatCurrency(selectedEmployee.taxable_compensation)}</dd>
                      <dt>Exempt benefits</dt><dd className="text-right">{formatCurrency(selectedEmployee.exempt_benefits)}</dd>
                      <dt>Employee contributions</dt><dd className="text-right">{formatCurrency(selectedEmployee.employee_contributions)}</dd>
                      <dt>Income tax withheld</dt><dd className="text-right">{formatCurrency(selectedEmployee.tax_withheld)}</dd>
                    </dl>
                    {selectedEmployee.prior_employer && (
                      <>
                        <h2 className="mt-5 text-sm font-bold text-slate-800">Prior employer ({report.tax_year})</h2>
                        {selectedEmployee.prior_employer.has_prior_employer ? (
                          <dl className="mt-2 grid grid-cols-2 gap-2 text-sm">
                            <dt>Employer</dt><dd className="text-right">{selectedEmployee.prior_employer.employer_name}</dd>
                            <dt>Employer TIN</dt><dd className="text-right">{selectedEmployee.prior_employer.employer_tin}</dd>
                            <dt>Employer address</dt><dd className="text-right">{selectedEmployee.prior_employer.employer_address || '?'}</dd>
                            <dt>Taxable compensation</dt><dd className="text-right">{formatCurrency(selectedEmployee.prior_employer.taxable_compensation)}</dd>
                            <dt>Non-taxable compensation</dt><dd className="text-right">{formatCurrency(selectedEmployee.prior_employer.non_taxable_compensation)}</dd>
                            <dt>Tax withheld</dt><dd className="text-right">{formatCurrency(selectedEmployee.prior_employer.tax_withheld)}</dd>
                          </dl>
                        ) : (
                          <p className="mt-2 text-sm text-slate-700">No prior employer during this tax year.</p>
                        )}
                      </>
                    )}
                    {!employeeMode && selectedEmployee.hired_in_tax_year && (
                      <PriorEmployerEditor
                        key={`${selectedEmployee.employee_id}:${report.tax_year}`}
                        employee={selectedEmployee}
                        taxYear={report.tax_year}
                        onSaved={() => {
                          const employeeId = selectedEmployee.employee_id
                          void runReport().then(() => setSelectedEmployeeId(employeeId))
                        }}
                      />
                    )}
                    <div className="mt-5 print:hidden">
                      {selectedEmployee.missing_fields.length > 0 ? (
                        <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
                          <p className="font-semibold">PDF printing is blocked until these source-data issues are resolved:</p>
                          <ul className="mt-2 list-disc pl-5">
                            {selectedEmployee.missing_fields.map((field) => <li key={field}>{field}</li>)}
                          </ul>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => printDraft(selectedEmployee)}
                          className="rounded-lg bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800"
                        >
                          Print / Save as PDF
                        </button>
                      )}
                    </div>
                  </section>
                )}
              </div>
            )}
          </>
        )}
      </main>
    </div>
  )
}

export default AnnualTaxCertificatesReport

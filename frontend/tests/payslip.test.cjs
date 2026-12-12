const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const ts = require('typescript')

const source = readFileSync(join(__dirname, '..', 'src', 'features', 'payroll', 'domain', 'payslip.ts'), 'utf8')
const moduleExports = {}
const code = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText
runInNewContext(code, { exports: moduleExports })
const { toPayslip, formatPeso, earningLabel } = moduleExports

test('maps backend payslip payload with decimal strings to numbers', () => {
  const payslip = toPayslip({
    status: 'CALCULATED',
    is_draft: true,
    company_name: 'Magnus',
    cutoff: { id: 'c1', code: 'C1', period_start: '2026-10-01', period_end: '2026-10-15', pay_date: '2026-10-20' },
    employee: { employee_no: '0003', full_name: 'Juan', base_rate: '35000.00', rate_type: 'MONTHLY', sss_no: '**-****372-8' },
    earnings: [
      { code: 'MONTHLY_BASE', kind: 'EARNING', minutes: 0, multiplier: '1', amount: '17500.00' },
      { code: 'ORDINARY_OT', kind: 'EARNING', minutes: 120, multiplier: '1.25', amount: '419.33' },
      { code: 'RICE', label: 'Rice', kind: 'NON_TAXABLE_BENEFIT', minutes: null, multiplier: null, amount: '1000.00' },
    ],
    deductions: [{ code: 'L1', label: 'Loan', kind: 'LOAN', amount: '1000.00', remaining_balance: '9000.00' }],
    totals: { total_earnings: '18919.33', total_deductions: '1000.00', net_pay: '17919.33' },
  }, { ORDINARY_OT: 'Ordinary overtime' })
  assert.equal(payslip.isDraft, true)
  assert.equal(payslip.employee.baseRate, 35000)
  assert.deepEqual(payslip.earnings.map((line) => line.label), ['Basic pay (monthly salary)', 'Ordinary overtime', 'Rice'])
  assert.equal(payslip.earnings[1].multiplier, 1.25)
  assert.equal(payslip.earnings[2].minutes, null)
  assert.equal(payslip.deductions[0].remainingBalance, 9000)
  assert.equal(payslip.totals.netPay, 17919.33)
  assert.equal(payslip.totals.taxableIncome, 0)
})

test('formats peso amounts with two decimals and sign', () => {
  assert.equal(formatPeso(15448.95), '₱15,448.95')
  assert.equal(formatPeso(-69.89), '-₱69.89')
  assert.equal(formatPeso(0), '₱0.00')
  assert.equal(earningLabel('NIGHT_REGULAR'), 'Night regular')
})

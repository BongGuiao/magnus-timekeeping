const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const ts = require('typescript')

const source = readFileSync(join(__dirname, '..', 'src', 'lib', 'punchedEmployeesCsv.ts'), 'utf8')
const moduleExports = {}
runInNewContext(ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, { exports: moduleExports })

test('exports all selected-date punches with Manila times and escaped CSV values', () => {
  const csv = moduleExports.punchedEmployeesCsv([
    {
      employee_code: 'EMP-01', employee_name: 'Doe, "Jane"',
      clock_in_at: '2026-12-03T23:15:00Z', clock_out_at: null,
      clock_in_location: 'Office, Manila',
    },
    {
      employee_code: 'EMP-02', employee_name: 'John',
      clock_in_at: null, clock_out_at: '2026-12-04T09:30:00Z',
      clock_in_location: null,
    },
  ])
  assert.match(csv.replace(/\u00a0|\u202f/g, ' '), /^\uFEFFEmployee number,Employee,Clock in,Clock out,Clock-in location\r\nEMP-01,"Doe, ""Jane""",07:15 ?AM,,"Office, Manila"\r\nEMP-02,John,,05:30 ?PM,Location not captured\r\n$/i)
})

test('exports one row per punch session', () => {
  const csv = moduleExports.punchedEmployeesCsv([{
    employee_code: '0274', employee_name: 'Romeo',
    clock_in_at: '2026-12-13T23:09:00Z', clock_out_at: null, clock_in_location: 'Site B',
    sessions: [
      { clock_in_at: '2026-12-13T23:00:00Z', clock_out_at: '2026-12-13T23:07:00Z', clock_in_location: 'Site A' },
      { clock_in_at: '2026-12-13T23:09:00Z', clock_out_at: null, clock_in_location: 'Site B' },
    ],
  }])
  assert.match(csv.replace(/\u00a0|\u202f/g, ' '), /\r\n0274,Romeo,07:00 ?AM,07:07 ?AM,Site A\r\n0274,Romeo,07:09 ?AM,,Site B\r\n$/i)
})

test('rejects spreadsheet formulas in employee or location fields', () => {
  const employee = { employee_code: 'EMP-01', employee_name: 'Jane', clock_in_at: null, clock_out_at: null, clock_in_location: null }
  assert.throws(() => moduleExports.punchedEmployeesCsv([{ ...employee, employee_name: '  =1+1' }]), /Employee.*spreadsheet formula/)
  assert.throws(() => moduleExports.punchedEmployeesCsv([{ ...employee, clock_in_location: '\tOffice' }]), /Clock-in location.*spreadsheet formula/)
})

const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const ts = require('typescript')

function load() {
  const source = readFileSync(join(__dirname, '..', 'src', 'lib', 'entitlementCsv.ts'), 'utf8')
  const code = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText
  const exports = {}
  runInNewContext(code, { exports })
  return exports
}

const entitlement = (overrides) => ({
  id: 'e', employee_id: 'emp', leave_type_id: 'vl', entitlement_year: 2026,
  opening_minutes: 0, granted_minutes: 0, accrued_minutes: 0, carryover_minutes: 0, adjustment_minutes: 0,
  used_minutes: 0, reserved_minutes: 0, expired_minutes: 0, converted_minutes: 0, available_minutes: 0,
  last_calculated_at: null, ...overrides,
})

test('employee entitlement CSV uses the import columns and leave units so it can be uploaded back', () => {
  const { buildEmployeeEntitlementsCsv } = load()
  const csv = buildEmployeeEntitlementsCsv('0800', [
    entitlement({ id: 'a', leave_type_id: 'vl', entitlement_year: 2025, granted_minutes: 4800 }),
    entitlement({ id: 'b', leave_type_id: 'sl', granted_minutes: 2400, used_minutes: 240, adjustment_minutes: -480 }),
    entitlement({ id: 'c', leave_type_id: 'ot', granted_minutes: 90 }),
  ], [
    { id: 'vl', leave_code: 'VL', unit_type: 'DAYS' },
    { id: 'sl', leave_code: 'SL', unit_type: 'DAYS' },
    { id: 'ot', leave_code: 'CTO', unit_type: 'HOURS' },
  ])
  assert.deepEqual(csv.trimEnd().split('\r\n'), [
    'employee_no,leave_code,entitlement_year,opening_balance,granted,accrued,carryover,adjustment,used,reserved,expired,converted',
    '0800,CTO,2026,0,1.5,0,0,0,0,0,0,0',
    '0800,SL,2026,0,5,0,0,-1,0.5,0,0,0',
    '0800,VL,2025,0,10,0,0,0,0,0,0,0',
  ])
})

test('employee entitlement CSV quotes and neutralizes unsafe text cells', () => {
  const { buildEmployeeEntitlementsCsv } = load()
  const csv = buildEmployeeEntitlementsCsv('=cmd', [entitlement({ leave_type_id: 'x' })], [
    { id: 'x', leave_code: 'A,B', unit_type: 'DAYS' },
  ])
  assert.equal(csv.split('\r\n')[1].split(',"')[0], "'=cmd")
  assert.ok(csv.includes('"A,B"'))
})

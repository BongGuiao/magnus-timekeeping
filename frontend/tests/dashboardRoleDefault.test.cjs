const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const ts = require('typescript')

function load(storage) {
  const source = readFileSync(join(__dirname, '..', 'src', 'types', 'role.ts'), 'utf8')
  const moduleExports = {}
  runInNewContext(ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText, {
    exports: moduleExports,
    localStorage: { getItem: (key) => storage[key] ?? null },
  })
  return moduleExports
}

test('user accounts with a supervisor role default to the supervisor dashboard', () => {
  const roles = load({ role: 'USER', role_codes: JSON.stringify(['EMPLOYEE', 'SUPERVISOR']) })
  assert.equal(roles.getSelectedDashboardRoleCode(), 'SUPERVISOR')
})

test('an explicit dashboard selection is kept', () => {
  const roles = load({
    role: 'USER', role_codes: JSON.stringify(['EMPLOYEE', 'SUPERVISOR']), dashboard_role_code: 'EMPLOYEE',
  })
  assert.equal(roles.getSelectedDashboardRoleCode(), 'EMPLOYEE')
})

test('employee-only accounts keep the employee dashboard', () => {
  const roles = load({ role: 'USER', role_codes: JSON.stringify(['EMPLOYEE']) })
  assert.equal(roles.getSelectedDashboardRoleCode(), 'EMPLOYEE')
})

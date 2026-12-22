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

test('auditor is a distinct dashboard mode, not the employee dashboard', () => {
  const roles = load({ role: 'USER', role_codes: JSON.stringify(['AUDITOR']) })
  assert.equal(roles.getSelectedDashboardRoleCode(), 'AUDITOR')
  assert.equal(roles.getSelectedDashboardRole(), 'auditor')
})

test('assigned employee and auditor modes can be selected independently', () => {
  for (const [code, mode] of [['AUDITOR', 'auditor'], ['EMPLOYEE', 'employee']]) {
    const roles = load({
      role: 'USER', role_codes: JSON.stringify(['EMPLOYEE', 'AUDITOR']), dashboard_role_code: code,
    })
    assert.equal(roles.getSelectedDashboardRole(), mode)
  }
  const roles = load({
    role: 'USER', role_codes: JSON.stringify(['EMPLOYEE']), dashboard_role_code: 'AUDITOR',
  })
  assert.equal(roles.getSelectedDashboardRole(), 'employee')
})

test('Auditor dashboard exposes audit tools without mounting operational dashboards', () => {
  const exports = {}
  const roles = load({
    role_codes: JSON.stringify(['EMPLOYEE', 'AUDITOR']), dashboard_role_code: 'AUDITOR',
  })
  const jsx = (type, props) => ({ type, props })
  const Overview = () => null
  runInNewContext(ts.transpileModule(
    readFileSync(join(__dirname, '..', 'src', 'pages', 'Dashboard.tsx'), 'utf8'), {
      compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
    },
  ).outputText, {
    exports,
    require(name) {
      if (name === 'react') return { useState: (initial) => [typeof initial === 'function' ? initial() : initial, () => {}], useEffect() {} }
      if (name === 'react/jsx-runtime') return { jsx, jsxs: jsx }
      if (name === '../types/role') return roles
      if (name === '../hooks/useLogout') return { useLogout: () => ({ logout() {} }) }
      if (name === '../components/dashboard/TeamOverview') return { __esModule: true, default: Overview }
      return {}
    },
  })
  const navigated = []
  const selected = exports.default({ employeeName: 'Test Auditor', onNavigate: (view) => navigated.push(view) })
  assert.equal(selected.type, exports.AuditorDashboard)
  const tree = selected.type(selected.props)
  function overviews(node) {
    if (Array.isArray(node)) return node.flatMap(overviews)
    if (!node || typeof node !== 'object') return []
    return node.type === Overview ? [node] : overviews(node.props?.children)
  }
  const [overview] = overviews(tree)
  assert.equal(overview.props.role, 'auditor')
  const tools = overview.props.reviews
  assert.equal(tools.length, 3)
  assert.equal(tools[2].label, 'Offline attendance audit')
  tools.slice(0, 2).forEach((tool) => tool.onClick())
  assert.deepEqual(navigated, ['application-audit', 'attendance-audit'])
})

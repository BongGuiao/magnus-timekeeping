const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const React = require('react')
const { renderToStaticMarkup } = require('react-dom/server')
const ts = require('typescript')

function load(file, dependencies = {}, globals = {}) {
  const exports = {}
  const code = ts.transpileModule(readFileSync(join(__dirname, '..', 'src', file), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  }).outputText
  runInNewContext(code, {
    exports, Error, ...globals,
    require: (name) => name in dependencies ? dependencies[name] : require(name),
  })
  return exports
}

const exportsApi = load(join('lib', 'hrAnalyticsExport.ts'))
const dataTable = load(join('components', 'common', 'DataTable.tsx'))
const report = {
  report: 'attendance', title: 'Attendance Trends', company_name: 'Assigned Company',
  period_start: '2026-11-01', period_end: '2026-11-30', as_of: '2026-11-30',
  generated_at: '2026-12-01T04:05:00Z', basis: 'Saved work-date attendance; missing records are not inferred absences.',
  metrics: [{ label: 'Late days', value: null, format: 'integer', detail: 'Missing saved lateness.' }],
  charts: [{ title: 'Recorded absences', kind: 'trend', unit: 'employee-days', points: [
    { label: 'Nov 1', value: 0 }, { label: 'Nov 2', value: 0 },
  ] }],
  tables: [{
    title: 'Attendance details', description: 'Saved attendance fields.',
    columns: [
      { key: 'employee_no', label: 'Employee number', format: 'text' },
      { key: 'employee', label: 'Employee', format: 'text' },
      { key: 'late', label: 'Late minutes', format: 'integer' },
    ],
    rows: Array.from({ length: 17 }, (_, index) => ({
      id: `row-${index}`, values: { employee_no: `E${index}`, employee: `Example, Employee ${index}`, late: index === 0 ? null : index },
    })),
    totals: { late: null },
  }],
  warnings: ['Missing source data must not be interpreted as zero.'],
}

test('CSV exports complete detail rows, report metadata, raw values, notes and incomplete totals', () => {
  const contents = exportsApi.hrAnalyticsCsv(report, 0)
  assert.match(contents, /Confidentiality,Detail section,Employee number,Employee,Late minutes,Report notes/)
  assert.match(contents, /Assigned Company,Attendance Trends,2026-11-01,2026-11-30,2026-11-30/)
  assert.match(contents, /E16,"Example, Employee 16",16,/)
  assert.match(contents, /E0,"Example, Employee 0",Incomplete,/)
  assert.match(contents, /Attendance details - TOTAL,,,Incomplete,/)
  assert.match(contents, /Missing source data must not be interpreted as zero/)
  const summary = exportsApi.hrAnalyticsCsv(report)
  assert.match(summary, /Late days,Incomplete,integer,Missing saved lateness/)
  assert.doesNotMatch(summary, /Example, Employee/)
  const empty = exportsApi.hrAnalyticsCsv({ ...report, tables: [{ ...report.tables[0], rows: [], totals: {} }] }, 0)
  assert.match(empty, /Assigned Company,Attendance Trends/)
  assert.match(empty, /Attendance details - NO RECORDS/)
})

test('CSV rejects unsafe spreadsheet values and never invents a requested detail table', () => {
  assert.throws(() => exportsApi.hrAnalyticsCsv({ ...report, company_name: '=1+1' }), /spreadsheet formula/)
  assert.throws(() => exportsApi.hrAnalyticsCsv({ ...report, tables: [{
    ...report.tables[0], rows: [{ id: 'bad', values: { employee_no: '@SUM(1)', employee: 'Name', late: 1 } }],
  }] }, 0), /spreadsheet formula/)
  assert.throws(() => exportsApi.hrAnalyticsCsv(report, 9), /not available/)
})

test('API sends only report kind, month, year and explicit cache refresh, and surfaces errors', async () => {
  const requests = []
  const api = load(join('lib', 'hrAnalyticsApi.ts'), {
    './apiClient': { apiClient: { async get(path, options) {
      requests.push({ path, params: options.params })
      return { data: { data: report } }
    } } },
  })
  await api.fetchHRAnalytics('attendance', 2026, 11)
  await api.fetchHRAnalytics('readiness', 2026, 11, true)
  assert.deepEqual(JSON.parse(JSON.stringify(requests)), [
    { path: '/payroll/reports/analytics/attendance', params: { year: 2026, month: 11, refresh: false } },
    { path: '/payroll/reports/analytics/readiness', params: { year: 2026, month: 11, refresh: true } },
  ])
  const failed = load(join('lib', 'hrAnalyticsApi.ts'), {
    './apiClient': { apiClient: { get() { throw new Error('Report service unavailable') } } },
  })
  await assert.rejects(() => failed.fetchHRAnalytics('headcount', 2026, 11), /service unavailable/)
})

function harness(initialRoles = ['HR_ADMIN'], initialMode = initialRoles[0]) {
  const cells = []
  const effects = []
  const listeners = new Map()
  let hook = 0
  let roles = initialRoles
  let mode = initialMode
  let response = report
  const requests = []
  const page = load(join('pages', 'HRAnalytics.tsx'), {
    react: {
      useState(initial) {
        const index = hook++
        if (!(index in cells)) cells[index] = typeof initial === 'function' ? initial() : initial
        return [cells[index], (value) => { cells[index] = typeof value === 'function' ? value(cells[index]) : value }]
      },
      useRef(initial) {
        const index = hook++
        if (!(index in cells)) cells[index] = { current: initial }
        return cells[index]
      },
      useEffect(effect) {
        const index = hook++
        if (!(index in cells)) effects.push(() => { cells[index] = effect() })
      },
    },
    '../components/dashboard/TopNav': { __esModule: true, default: () => null },
    '../components/common/DataTable': dataTable,
    '../hooks/useLogout': { useLogout: () => ({ logout() {} }) },
    '../types/role': { getAvailableRoleCodes: () => roles, getSelectedDashboardRoleCode: () => mode },
    '../lib/hrAnalyticsApi': { async fetchHRAnalytics(...args) {
      requests.push(args)
      if (response instanceof Error) throw response
      return response
    } },
    '../lib/hrAnalyticsExport': exportsApi,
  }, {
    window: {
      addEventListener(name, callback) { listeners.set(name, callback) },
      removeEventListener(name) { listeners.delete(name) },
    },
  })
  return {
    render() {
      hook = 0
      const tree = page.default({ employeeName: 'HR Admin' })
      while (effects.length) effects.shift()()
      return tree
    },
    chart: page.AnalyticsChartPanel,
    roles(value) { roles = value; listeners.get('dashboard-role-change')?.() },
    mode(value) { mode = value; listeners.get('dashboard-role-change')?.() },
    response(value) { response = value },
    requests,
  }
}

function find(node, predicate) {
  if (Array.isArray(node)) return node.map((item) => find(item, predicate)).find(Boolean)
  if (!React.isValidElement(node)) return null
  if (predicate(node)) return node
  return find(node.props.children, predicate)
}

const settle = () => new Promise((resolve) => setImmediate(resolve))
function generate(view) {
  const form = find(view.render(), (node) => node.type === 'form')
  form.props.onSubmit({ preventDefault() {} })
}

test('page runs only on demand, has five reports and never offers a company selector', async () => {
  const view = harness()
  let tree = view.render()
  assert.equal(view.requests.length, 0)
  for (const kind of ['headcount', 'attendance', 'overtime', 'readiness', 'completeness']) {
    assert.ok(find(tree, (node) => node.props.id === `analytics-tab-${kind}`))
  }
  assert.equal(find(tree, (node) => node.type === 'select'), undefined)
  generate(view)
  await settle()
  tree = view.render()
  const html = renderToStaticMarkup(tree)
  assert.match(html, /Assigned Company/)
  assert.match(html, /Reporting basis/)
  assert.match(html, /Incomplete/)
  assert.match(html, /Confidential - HR Admin only/)
  assert.match(html, /all 17 records/)
  // The screen table is paginated, while the independent print table contains every row.
  assert.match(html, /Showing 1 to 15 of 17/)
  assert.match(html, /Example, Employee 16/)
  const refresh = find(tree, (node) => node.type === 'button'
    && React.Children.toArray(node.props.children).some((child) => typeof child === 'string' && child.includes('Refresh saved data')))
  await refresh.props.onClick()
  await settle()
  assert.equal(view.requests[1][3], true)
})

test('non-HR roles cannot load data, and access changes clear loaded confidential information', async () => {
  const denied = harness(['SYSTEM_ADMIN'])
  assert.match(renderToStaticMarkup(denied.render()), /Only HR Admins/)
  assert.equal(denied.requests.length, 0)
  const view = harness()
  generate(view)
  await settle()
  assert.match(renderToStaticMarkup(view.render()), /Example, Employee/)
  view.roles(['EMPLOYEE'])
  assert.doesNotMatch(renderToStaticMarkup(view.render()), /Example, Employee|Export summary/)
})

test('HR assignment alone does not show the report outside HR_ADMIN mode, and switching mode clears data', async () => {
  const denied = harness(['HR_ADMIN', 'EMPLOYEE'], 'EMPLOYEE')
  assert.match(renderToStaticMarkup(denied.render()), /Only HR Admins in HR_ADMIN mode/)
  assert.equal(denied.requests.length, 0)
  const view = harness(['HR_ADMIN', 'EMPLOYEE'])
  let resolve
  view.response(new Promise((done) => { resolve = done }))
  generate(view)
  view.mode('EMPLOYEE')
  resolve(report)
  await settle()
  assert.doesNotMatch(renderToStaticMarkup(view.render()), /Example, Employee|Export summary/)
  view.mode('HR_ADMIN')
  view.response(report)
  generate(view)
  await settle()
  assert.match(renderToStaticMarkup(view.render()), /Example, Employee/)
  view.mode('EMPLOYEE')
  assert.doesNotMatch(renderToStaticMarkup(view.render()), /Example, Employee|Export summary/)
})

test('navigation places HR Analytics last in Reports and hides its menu and open tab outside HR_ADMIN mode', () => {
  function navigation(roles, mode) {
    const TopNav = load(join('components', 'dashboard', 'TopNav.tsx'), {
      react: {
        useEffect() {}, useLayoutEffect() {}, useRef: () => ({ current: null }),
        useState(initial) { return [typeof initial === 'function' ? initial() : initial, () => {}] },
      },
      './WorkspaceTabsContext': { useWorkspaceTabs: () => ({
        views: ['dashboard', 'hr-analytics'], activeView: 'dashboard', onSelect() {}, onClose() {},
      }) },
      '../../lib/companyApi': {},
      '../../lib/settingsCsv': { isSettingsCsvView: () => false, SETTINGS_CSV_PERMISSIONS: {} },
      '../../hooks/useCompanySetupSelection': { useCompanySetupSelection: () => ({ companyId: '', selectCompany() {} }) },
      '../../types/role': {
        getAvailableRoleCodes: () => roles, getSelectedDashboardRoleCode: () => mode,
        canPreviewDashboardRoles: () => false, hasPermission: () => true, hasAnyPermission: () => true,
        isSystemAdmin: () => roles.includes('SYSTEM_ADMIN'), normalizeDashboardRole: () => 'administrator',
      },
    }, { localStorage: { getItem: () => 'admin' } }).default
    return renderToStaticMarkup(TopNav({ activeView: 'dashboard' }))
  }
  const hr = navigation(['HR_ADMIN', 'EMPLOYEE'], 'HR_ADMIN')
  assert.ok(hr.indexOf('Monthly Contributions and WTax') < hr.indexOf('HR Analytics'))
  for (const mode of ['EMPLOYEE', 'SUPERVISOR', 'SYSTEM_ADMIN']) {
    assert.doesNotMatch(navigation(['HR_ADMIN', mode], mode), /HR Analytics/)
  }
  assert.doesNotMatch(navigation(['SYSTEM_ADMIN'], 'HR_ADMIN'), /HR Analytics/)
})

test('late responses cannot repopulate a report after changing its period or report card', async () => {
  for (const action of ['period', 'report', 'role']) {
    const view = harness()
    let resolve
    view.response(new Promise((done) => { resolve = done }))
    generate(view)
    const tree = view.render()
    if (action === 'period') {
      find(tree, (node) => node.type === 'input' && node.props.type === 'month').props.onChange({ target: { value: '2026-10' } })
    } else if (action === 'report') {
      find(tree, (node) => node.props.id === 'analytics-tab-readiness').props.onClick()
    } else {
      view.roles(['EMPLOYEE'])
    }
    resolve(report)
    await settle()
    assert.doesNotMatch(renderToStaticMarkup(view.render()), /Example, Employee|Export summary/)
  }
})

test('service errors remain explicit rather than displaying zero or an empty successful report', async () => {
  const view = harness()
  view.response(new Error('Saved payroll is unavailable'))
  generate(view)
  await settle()
  const html = renderToStaticMarkup(view.render())
  assert.match(html, /role="alert"/)
  assert.match(html, /Saved payroll is unavailable/)
  assert.doesNotMatch(html, /Export summary CSV/)
})

test('zero-valued and empty charts have finite geometry and expose exact chart values', () => {
  const { chart: Chart } = harness()
  const html = renderToStaticMarkup(React.createElement(Chart, { chart: report.charts[0] }))
  assert.doesNotMatch(html, /NaN|Infinity/)
  assert.match(html, /View exact chart values/)
  assert.match(html, /Nov 1: 0 employee-days/)
  const empty = renderToStaticMarkup(React.createElement(Chart, { chart: { ...report.charts[0], points: [] } }))
  assert.match(empty, /No recorded data/)
})

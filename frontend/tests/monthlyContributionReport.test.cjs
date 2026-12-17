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

const csv = load(join('lib', 'monthlyContributionCsv.ts'))
const amounts = {
  sss_employee: '100.00', sss_employer: '200.00',
  philhealth_employee: '50.00', philhealth_employer: '100.00',
  pagibig_employee: '25.00', pagibig_employer: '50.00', withholding_tax: '10.00',
}
const identifiers = {
  sss_no: '0000000001', philhealth_no: '000000000002',
  pagibig_no: '000000000003', tin_no: '000-000-004-000',
}
const report = {
  company_name: 'Assigned Company', year: 2026, month: 12, payroll_group_id: null,
  payroll_groups: [{ id: 'group', name: 'Group A' }],
  employees: [{ employee_id: 'employee', employee_no: 'E001', employee_name: 'Example, Employee', warnings: [], ...identifiers, ...amounts }],
  totals: amounts,
}

test('CSV exports selected agency columns, company, month, exact amounts and totals', () => {
  const contents = csv.monthlyContributionCsv(report, 'SSS')
  assert.match(contents, /Company,Payment month,Payroll group,View,Employee number,Employee,SSS number,SSS EE,SSS ER,Warnings/)
  assert.match(contents, /Assigned Company,2026-12,All payroll groups,SSS,E001,"Example, Employee",0000000001,100.00,200.00/)
  assert.match(contents, /,,?TOTAL,,100.00,200.00,/)
  assert.doesNotMatch(contents, /PhilHealth EE|WTax/)
  assert.equal(csv.contributionColumns('All programs').length, 7)
})

test('CSV preserves incomplete amounts and warnings, and rejects spreadsheet formulas', () => {
  const incomplete = {
    ...report,
    employees: [{ ...report.employees[0], sss_employee: null, warnings: ['Missing saved data.'] }],
    totals: { ...amounts, sss_employee: null },
  }
  const contents = csv.monthlyContributionCsv(incomplete, 'SSS')
  assert.match(contents, /Incomplete,200.00,Missing saved data./)
  assert.match(contents, /TOTAL,,Incomplete,200.00,Incomplete source data/)
  assert.throws(() => csv.monthlyContributionCsv({
    ...report, company_name: '=HYPERLINK("https://example.invalid")',
  }, 'All programs'), /spreadsheet formula/)
  const refund = {
    ...report, employees: [{ ...report.employees[0], withholding_tax: '-10.00' }],
    totals: { ...amounts, withholding_tax: '-10.00' },
  }
  assert.match(csv.monthlyContributionCsv(refund, 'WTax'), /TOTAL,,-10.00/)
})

test('agency exports include only the matching identifier; all-program export includes all four', () => {
  for (const [view, key] of [
    ['SSS', 'sss_no'], ['PhilHealth', 'philhealth_no'], ['Pag-IBIG', 'pagibig_no'], ['WTax', 'tin_no'],
  ]) {
    const contents = csv.monthlyContributionCsv(report, view)
    assert.ok(contents.includes(identifiers[key]), `${view} must include its identifier without losing leading zeros`)
    for (const [otherKey, value] of Object.entries(identifiers)) {
      if (otherKey !== key) assert.ok(!contents.includes(value), `${view} must not include ${otherKey}`)
    }
  }
  const contents = csv.monthlyContributionCsv(report, 'All programs')
  for (const value of Object.values(identifiers)) assert.ok(contents.includes(value))
  const missing = { ...report, employees: [{ ...report.employees[0], sss_no: null }] }
  assert.match(csv.monthlyContributionCsv(missing, 'SSS'), /Not recorded,100.00,200.00/)
  assert.throws(() => csv.monthlyContributionCsv({
    ...report, employees: [{ ...report.employees[0], sss_no: '=1+1' }],
  }, 'SSS'), /spreadsheet formula/)
})

test('API sends period and optional payroll group only, never a company selection', async () => {
  const requests = []
  const api = load(join('lib', 'monthlyContributionReportApi.ts'), {
    './apiClient': { apiClient: { async get(path, options) {
      requests.push({ path, params: options.params })
      return { data: { data: report } }
    } } },
  })
  await api.fetchMonthlyContributions(2026, 12, '')
  await api.fetchMonthlyContributions(2026, 12, 'group')
  assert.deepEqual(JSON.parse(JSON.stringify(requests)), [
    { path: '/payroll/reports/monthly-contributions', params: { year: 2026, month: 12 } },
    { path: '/payroll/reports/monthly-contributions', params: { year: 2026, month: 12, payroll_group_id: 'group' } },
  ])
})

function harness(initialRoles = ['HR_ADMIN']) {
  const cells = []
  const effects = []
  const listeners = new Map()
  let hook = 0
  let roles = initialRoles
  let response = report
  const requests = []
  const downloads = []
  const timers = []
  const revokedUrls = []
  let downloadBlob
  let prints = 0
  const hooks = {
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
      if (!(index in cells)) effects.push(() => { cells[index] = { cleanup: effect() } })
    },
  }
  const page = load(join('pages', 'MonthlyContributionsReport.tsx'), {
    react: hooks,
    '../components/dashboard/TopNav': { __esModule: true, default: () => null },
    '../hooks/useLogout': { useLogout: () => ({ logout() {} }) },
    '../types/role': { getAvailableRoleCodes: () => roles },
    '../lib/monthlyContributionReportApi': { async fetchMonthlyContributions(...args) {
      requests.push(args)
      if (response instanceof Error) throw response
      return response
    } },
    '../lib/monthlyContributionCsv': csv,
  }, {
    Blob,
    URL: {
      createObjectURL(blob) { downloadBlob = blob; return 'blob:report-test' },
      revokeObjectURL(url) { revokedUrls.push(url) },
    },
    document: {
      body: { appendChild(link) { link.attached = true } },
      createElement() {
        return {
          click() {
            assert.equal(this.attached, true)
            downloads.push({ filename: this.download, blob: downloadBlob })
          },
          remove() { this.attached = false },
        }
      },
    },
    window: {
      addEventListener(name, callback) { listeners.set(name, callback) },
      removeEventListener(name) { listeners.delete(name) },
      print() { prints++ },
      setTimeout(callback) { timers.push(callback) },
    },
  })
  return {
    render() {
      hook = 0
      const tree = page.default({ employeeName: 'HR Admin' })
      while (effects.length) effects.shift()()
      return tree
    },
    response(value) { response = value },
    roles(value) { roles = value; listeners.get('dashboard-role-change')?.() },
    requests,
    downloads,
    revokedUrls,
    runTimers() { while (timers.length) timers.shift()() },
    prints: () => prints,
  }
}

function find(node, predicate) {
  if (Array.isArray(node)) return node.map((item) => find(item, predicate)).find(Boolean)
  if (!React.isValidElement(node)) return null
  if (predicate(node)) return node
  return find(node.props.children, predicate)
}

function submit(tree) {
  return find(tree, (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
}

function select(tree, label) {
  const field = find(tree, (node) => node.type === 'label'
    && React.Children.toArray(node.props.children)[0] === label)
  assert.ok(field, `Missing ${label} field`)
  return find(field, (node) => node.type === 'select')
}

const settle = () => new Promise((resolve) => setImmediate(resolve))

test('page denies non-HR roles and removes loaded data after access changes', async () => {
  const denied = harness(['SYSTEM_ADMIN'])
  assert.match(renderToStaticMarkup(denied.render()), /Only HR Admins/)
  assert.equal(denied.requests.length, 0)
  const view = harness()
  submit(view.render())
  await settle()
  assert.match(renderToStaticMarkup(view.render()), /Example, Employee/)
  view.roles(['EMPLOYEE'])
  assert.doesNotMatch(renderToStaticMarkup(view.render()), /Example, Employee|Export CSV/)
})

test('page displays separate shares, agency views, totals and company as read-only text', async () => {
  const view = harness()
  let tree = view.render()
  assert.equal(find(tree, (node) => node.type === 'button' && node.props.children === 'Print').props.disabled, true)
  submit(tree)
  await settle()
  tree = view.render()
  let html = renderToStaticMarkup(tree)
  assert.match(html, /Assigned Company/)
  assert.match(html, /SSS EE|SSS ER/)
  assert.match(html, /PhilHealth EE/)
  assert.match(html, /Totals/)
  for (const value of Object.values(identifiers)) assert.ok(html.includes(value))
  assert.equal(find(tree, (node) => node.type === 'option' && node.props.children === 'Assigned Company'), undefined)
  select(tree, 'Report view').props.onChange({ target: { value: 'SSS' } })
  tree = view.render()
  html = renderToStaticMarkup(tree)
  assert.match(html, /SSS EE/)
  assert.doesNotMatch(html, /PhilHealth EE/)
  assert.match(html, /SSS number/)
  assert.ok(html.includes(identifiers.sss_no))
  for (const key of ['philhealth_no', 'pagibig_no', 'tin_no']) assert.ok(!html.includes(identifiers[key]))
  find(tree, (node) => node.type === 'button' && node.props.children === 'Print').props.onClick()
  assert.equal(view.prints(), 1)
  select(tree, 'Payroll group').props.onChange({ target: { value: 'group' } })
  submit(view.render())
  await settle()
  assert.equal(view.requests[1][2], 'group')
})

test('filter changes discard stale responses and report errors remain visible', async () => {
  const view = harness()
  let resolve
  view.response(new Promise((done) => { resolve = done }))
  submit(view.render())
  select(view.render(), 'Payment month').props.onChange({ target: { value: '1' } })
  resolve(report)
  await settle()
  assert.doesNotMatch(renderToStaticMarkup(view.render()), /Example, Employee/)
  view.response(new Error('Report unavailable'))
  submit(view.render())
  await settle()
  assert.match(renderToStaticMarkup(view.render()), /Report unavailable/)
})

test('CSV download uses the displayed agency and delays releasing the blob URL', async () => {
  const view = harness()
  submit(view.render())
  await settle()
  select(view.render(), 'Report view').props.onChange({ target: { value: 'SSS' } })
  const tree = view.render()
  find(tree, (node) => node.type === 'button' && node.props.children === 'Export CSV').props.onClick()
  assert.equal(view.downloads.length, 1)
  assert.equal(view.downloads[0].filename, 'monthly-contributions-2026-12-sss.csv')
  assert.match(await view.downloads[0].blob.text(), /SSS EE,SSS ER/)
  assert.deepEqual(view.revokedUrls, [])
  view.runTimers()
  assert.deepEqual(view.revokedUrls, ['blob:report-test'])
})

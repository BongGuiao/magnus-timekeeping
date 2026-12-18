const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const ts = require('typescript')

function load(file, dependencies) {
  const exports = {}
  const code = ts.transpileModule(readFileSync(join(__dirname, '..', 'src', file), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  }).outputText
  runInNewContext(code, {
    exports, Error,
    require(name) {
      if (name in dependencies) return dependencies[name]
      throw new Error(`Unexpected import: ${name}`)
    },
  })
  return exports
}

function find(node, predicate) {
  if (!node || typeof node !== 'object') return undefined
  if (Array.isArray(node)) return node.map((child) => find(child, predicate)).find(Boolean)
  return predicate(node) ? node : find(node.props?.children, predicate)
}

const flush = () => new Promise((resolve) => setImmediate(resolve))
const company = { id: 'authorized-company', company_code: 'TEST', legal_name: 'Test company' }
const snapshot = {
  company_id: company.id, company_code: company.company_code, employee_code: 'TEST-EMP', employee_name: 'Test Employee',
  from_date: '2026-12-12', to_date: '2026-12-18',
  recorded_count: 42, rejected_count: 1, review_count: 7, missing_gps_count: 0,
  entries: [{
    id: 'recorded-punch', work_date: '2026-12-18', punched_at: '2026-12-18T00:00:00Z',
    action: 'CLOCK_IN', outcome: 'RECORDED', latitude: 14.6, longitude: 121, accuracy_meters: 5,
    record_status: 'VALID', corrected_at: null, location_name: null, client_channel: 'mobile',
    rule_code: null, reason: null, repeated_coordinate_count: 0, previous_event_id: null,
    distance_from_previous_meters: null, speed_from_previous_kmh: null,
    indicators: [{ code: 'HIGH_TRAVEL_SPEED', level: 'review', message: 'Backend review indicator.' }],
  }],
}

async function createPage(api) {
  const states = []
  const refs = []
  let index = 0
  let refIndex = 0
  let mounted = false
  const effects = []
  const jsx = (type, props) => ({ type, props })
  const Page = load(join('pages', 'AttendanceAudit.tsx'), {
    react: {
      useState(initial) {
        const key = index++
        if (!(key in states)) states[key] = typeof initial === 'function' ? initial() : initial
        return [states[key], (value) => {
          states[key] = typeof value === 'function' ? value(states[key]) : value
        }]
      },
      useRef(initial) {
        const key = refIndex++
        if (!(key in refs)) refs[key] = { current: initial }
        return refs[key]
      },
      useEffect(callback) { if (!mounted) effects.push(callback) },
    },
    'react/jsx-runtime': { jsx, jsxs: jsx },
    '../components/dashboard/TopNav': {},
    '../components/common/SortHeader': { default: 'SortHeader' },
    '../hooks/useLogout': { useLogout: () => ({ logout() {} }) },
    '../lib/officialBusinessApi': { formatManilaDateTime: (value) => value },
    '../lib/attendanceAuditApi': {
      fetchAttendanceAudit: async () => snapshot,
      ...api,
    },
  }).default
  const render = () => {
    index = 0
    refIndex = 0
    const tree = Page({ employeeName: 'Test Employee' })
    mounted = true
    return tree
  }
  render()
  effects.forEach((effect) => effect())
  await flush()
  return { render }
}

test('attendance audit sends filters to backend and renders backend counts and indicators unchanged', async () => {
  let received
  const page = await createPage({ fetchAttendanceAudit: async (...filters) => { received = filters; return snapshot } })
  let tree = page.render()
  assert.equal(find(tree, (node) => node.type === 'select'), undefined)
  find(tree, (node) => node.type === 'input' && !node.props.type).props.onChange({ target: { value: ' TEST-EMP ' } })
  tree = page.render()
  find(tree, (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
  assert.equal(find(page.render(), (node) => node.type === 'fieldset').props.disabled, true)
  await flush()
  tree = page.render()
  assert.equal(received[0], 'TEST-EMP')
  assert.equal(received[3], 'punched_at')
  assert.equal(received[4], 'asc')
  assert.ok(find(tree, (node) => node.type === 'dd' && node.props.children === 42))
  assert.ok(find(tree, (node) => node.type === 'dd' && node.props.children === 7))
  assert.ok(find(tree, (node) => node.type === 'p' && node.props.children === 'Backend review indicator.'))
})

test('attendance audit shows backend denial rather than an empty successful review', async () => {
  const page = await createPage({ fetchAttendanceAudit: async () => { throw new Error('AUDITOR access is required.') } })
  find(page.render(), (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
  await flush()
  const tree = page.render()
  assert.equal(find(tree, (node) => node.props.role === 'alert').props.children, 'AUDITOR access is required.')
  assert.equal(find(tree, (node) => node.type === 'table'), undefined)
})

test('attendance audit API preserves server payload and sends scoped query parameters', async () => {
  let received
  const api = load(join('lib', 'attendanceAuditApi.ts'), {
    './auditCsv': {},
    './attendanceApi': { getAttendanceErrorMessage: (error) => error.message },
    './apiClient': { apiClient: { get: async (...args) => { received = args; return { data: { data: snapshot } } } } },
  })
  assert.equal(await api.fetchAttendanceAudit('TEST-EMP', snapshot.from_date, snapshot.to_date), snapshot)
  assert.equal(received[0], '/attendance/audit/patterns')
  assert.equal('company_id' in received[1].params, false)
  assert.equal(received[1].params.employee_code, 'TEST-EMP')
  assert.equal(received[1].params.from_date, snapshot.from_date)
  assert.equal(received[1].params.to_date, snapshot.to_date)
})

test('attendance sorting uses backend order, toggles direction and exports the displayed scope', async () => {
  const calls = []
  let exported
  const page = await createPage({
    fetchAttendanceAudit: async (...args) => { calls.push(args); return snapshot },
    exportAttendanceAudit: async (...args) => { exported = args },
  })
  find(page.render(), (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
  await flush()
  find(page.render(), (node) => node.props.label === 'GPS / accuracy').props.onClick()
  await flush()
  assert.equal(calls.at(-1)[0], snapshot.employee_code)
  assert.equal(calls.at(-1)[1], snapshot.from_date)
  assert.equal(calls.at(-1)[3], 'accuracy_meters')
  assert.equal(calls.at(-1)[4], 'asc')
  find(page.render(), (node) => node.props.label === 'GPS / accuracy').props.onClick()
  await flush()
  assert.equal(calls.at(-1)[4], 'desc')
  find(page.render(), (node) => node.type === 'button' && node.props.children === 'Export CSV').props.onClick()
  await flush()
  assert.equal(exported[0], snapshot)
  assert.equal(exported[1], 'accuracy_meters')
  assert.equal(exported[2], 'desc')
})

test('attendance export errors are visible without discarding evidence', async () => {
  const page = await createPage({ exportAttendanceAudit: async () => { throw new Error('Export denied.') } })
  find(page.render(), (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
  await flush()
  find(page.render(), (node) => node.type === 'button' && node.props.children === 'Export CSV').props.onClick()
  await flush()
  assert.equal(find(page.render(), (node) => node.props.role === 'alert').props.children, 'Export denied.')
  assert.ok(find(page.render(), (node) => node.type === 'table'))
})

test('attendance CSV requests all applied rows without pagination or a company override', async () => {
  let received
  const api = load(join('lib', 'attendanceAuditApi.ts'), {
    './attendanceApi': {},
    './apiClient': {},
    './auditCsv': { downloadAuditCsv: async (...args) => { received = args } },
  })
  await api.exportAttendanceAudit(snapshot, 'outcome', 'desc')
  assert.equal(received[0], '/attendance/audit/patterns/export')
  assert.equal(received[1].employee_code, snapshot.employee_code)
  assert.equal(received[1].sort_by, 'outcome')
  assert.equal(received[1].sort_direction, 'desc')
  assert.equal('page' in received[1], false)
  assert.equal('company_id' in received[1], false)
})

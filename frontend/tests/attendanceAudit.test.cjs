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

function createOfflineAudit(api, scope = 'team') {
  const states = []
  let index = 0
  const jsx = (type, props) => ({ type, props })
  const Panel = load(join('features', 'attendance', 'OfflineAttendanceAuditPanel.tsx'), {
    react: {
      useState(initial) {
        const key = index++
        if (!(key in states)) states[key] = typeof initial === 'function' ? initial() : initial
        return [states[key], (value) => { states[key] = typeof value === 'function' ? value(states[key]) : value }]
      },
    },
    'react/jsx-runtime': { jsx, jsxs: jsx },
    '../../lib/offlineAttendanceApi': api,
    '../../lib/officialBusinessApi': { formatManilaDateTime: (value) => value },
  }).default
  return () => { index = 0; return Panel({ scope }) }
}

test('offline audit displays closed review evidence and sends selected scope and filters', async () => {
  let received
  const render = createOfflineAudit({ fetchOfflineAudit: async (...args) => {
    received = args
    return { items: [{
      event_id: 'event-1', employee_code: '0756', action: 'clock_in',
      captured_at: 'capture', received_at: 'receive', status: 'NEEDS_REVIEW',
      reason: 'Untrusted clock', clock_trusted: false, attendance_id: null,
      reviewed_at: 'reviewed', reviewer_code: 'SUP-1', review_notes: 'Handled',
      location: { latitude: 14.6, longitude: 121.01, accuracy_meters: 10, geofences: [
        { name: 'Office', location_type: 'OFFICE', shape: 'CIRCLE', radius_meters: 100, distance_meters: 25.5, fits_snapshot: true },
        { name: 'Polygon site', location_type: 'OFFICE', shape: 'POLYGON', radius_meters: null, distance_meters: null, fits_snapshot: null },
      ] },
    }], next_offset: null }
  } })
  find(render(), (node) => node.type === 'select').props.onChange({ target: { value: 'closed' } })
  find(render(), (node) => node.type === 'input' && !node.props.type).props.onChange({ target: { value: '0756' } })
  find(render(), (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
  await flush()
  assert.equal(received[0], 'team')
  assert.equal(received[3], 'closed')
  assert.equal(received[4], '0756')
  assert.ok(find(render(), (node) => node.props?.children === 'Needs review - closed without applying'))
  assert.ok(find(render(), (node) => node.props?.children === 'Handled'))
  assert.ok(find(render(), (node) => node.props?.children === 'Not applied'))
  assert.ok(find(render(), (node) => node.props?.children === 'GPS reading fits saved circle'))
  assert.ok(find(render(), (node) => Array.isArray(node.props?.children) && node.props.children.includes('Polygon site')))
  assert.ok(find(render(), (node) => Array.isArray(node.props?.children) && node.props.children.includes('25.5 m')))
})

test('offline audit displays authorization failures instead of an empty report', async () => {
  const render = createOfflineAudit({ fetchOfflineAudit: async () => { throw new Error('Access denied') } }, 'auditor')
  find(render(), (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
  await flush()
  assert.equal(find(render(), (node) => node.props?.role === 'alert').props.children, 'Access denied')
  assert.equal(find(render(), (node) => node.type === 'table'), undefined)
})

test('offline audit distinguishes reviewer decisions from automatic outcomes', async () => {
  const render = createOfflineAudit({ fetchOfflineAudit: async () => ({
    items: [
      { status: 'REJECTED', reviewed_at: 'reviewed' },
      { status: 'REJECTED', reviewed_at: null },
      { status: 'ACCEPTED', reviewed_at: 'reviewed' },
      { status: 'ACCEPTED', reviewed_at: null },
    ].map(({ status, reviewed_at }, index) => ({
      event_id: `event-${index}`, employee_code: '0756', action: 'clock_in',
      captured_at: 'capture', received_at: 'receive', status,
      reason: 'Untrusted clock', clock_trusted: false, attendance_id: null,
      reviewed_at, reviewer_code: reviewed_at ? 'SUP-1' : null,
      review_notes: reviewed_at ? 'Incorrect punch' : null,
      location: { latitude: null, longitude: null, accuracy_meters: null, geofences: [] },
    })),
    next_offset: null,
  }) })
  find(render(), (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
  await flush()
  assert.ok(find(render(), (node) => node.props?.children === 'Disapproved'))
  assert.ok(find(render(), (node) => node.props?.children === 'Rejected by system'))
  assert.ok(find(render(), (node) => node.props?.children === 'Approved'))
  assert.ok(find(render(), (node) => node.props?.children === 'Accepted automatically'))
  assert.ok(find(render(), (node) => node.props?.children === 'Incorrect punch'))
})

test('offline audit API sends the selected scope and omits a blank employee filter', async () => {
  let received
  const api = load(join('lib', 'offlineAttendanceApi.ts'), {
    axios: { AxiosError: class AxiosError extends Error {} },
    './apiClient': { apiClient: { get: async (...args) => {
      received = args
      return { data: { data: { items: [], next_offset: null } } }
    } } },
  })
  await api.fetchOfflineAudit('auditor', '2026-12-01', '2026-12-22', 'closed', ' ', 50)
  assert.equal(received[0], '/attendance/audit/offline')
  assert.equal(received[1].params.scope, 'auditor')
  assert.equal(received[1].params.state, 'closed')
  assert.equal(received[1].params.offset, 50)
  assert.equal('employee_code' in received[1].params, false)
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

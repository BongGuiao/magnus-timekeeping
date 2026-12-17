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
    exports,
    require(name) {
      if (name in dependencies) return dependencies[name]
      throw new Error(`Unexpected import: ${name}`)
    },
    document: { getElementById: () => null },
  })
  return exports
}

const period = load(join('lib', 'overtimePeriod.ts'), {})
const entry = {
  attendanceId: 'attendance', date: '2026-10-12', status: 'present',
  timeIn: '2026-10-12T01:00:00Z', timeOut: '2026-10-12T11:00:00Z',
  regularOvertimeMinutes: 120, nightDifferentialOvertimeMinutes: 0,
}
const application = {
  id: 'application', application_no: 'OT-1', attendance_record_id: 'attendance',
  attendance_date: '2026-10-12', overtime_type: 'REGULAR_OVERTIME', status: 'PENDING',
  requested_start_at: '2026-10-12T09:00:00Z', requested_end_at: '2026-10-12T10:00:00Z',
  requested_minutes: 60, potential_ot_minutes: 120, reason: 'Finish work', payroll_posted: false,
}
const flush = () => new Promise((resolve) => setImmediate(resolve))

function find(node, predicate) {
  if (!node || typeof node !== 'object') return undefined
  if (Array.isArray(node)) return node.map((child) => find(child, predicate)).find(Boolean)
  return predicate(node) ? node : find(node.props?.children, predicate)
}

async function createPage(api) {
  const states = []
  let index = 0
  let mounted = false
  let effect
  const jsx = (type, props) => ({ type, props })
  const component = load(join('pages', 'OvertimeApplication.tsx'), {
    react: {
      useState(initial) {
        const key = index++
        if (!(key in states)) states[key] = initial
        return [states[key], (value) => {
          states[key] = typeof value === 'function' ? value(states[key]) : value
        }]
      },
      useEffect(callback) { if (!mounted) effect = callback },
    },
    'react/jsx-runtime': { jsx, jsxs: jsx },
    'lucide-react': {},
    '../components/common/AttendanceDeadlines': {},
    '../components/common/DateTimeFields': {},
    '../features/help/HelpLink': {},
    '../components/dashboard/TopNav': {},
    '../hooks/useLogout': { useLogout: () => ({ logout() {} }) },
    '../lib/attendanceApi': api,
    '../lib/overtimePeriod': period,
  }).default
  const render = () => {
    index = 0
    const tree = component({ employeeName: 'Employee' })
    mounted = true
    return tree
  }
  render()
  effect()
  await flush()
  return { render }
}

test('web maps server filing and per-application editing options separately', async () => {
  const record = {
    attendance_id: 'attendance', date: entry.date, status: 'present',
    time_in: entry.timeIn, time_out: entry.timeOut,
    regular_overtime_minutes: 120, night_differential_overtime_minutes: 0,
  }
  const api = load(join('lib', 'attendanceApi.ts'), {
    axios: {},
    './attendanceDevice': {},
    './apiClient': { apiClient: { get: async (path) => {
      assert.equal(path, '/attendance/overtime-attendance-options')
      return { data: { data: {
        cutoff: { cutoff_code: 'OCT-1' }, records: [], editing_records: { application: record },
      } } }
    } } },
  })
  const snapshot = await api.fetchOvertimeAttendanceOptions()
  assert.equal(snapshot.entries.length, 0)
  assert.equal(snapshot.editingEntries.application.regularOvertimeMinutes, 120)
})

test('web can edit a pending application even when no new filing date remains', async () => {
  let refreshes = 0
  let updates = 0
  const page = await createPage({
    fetchOvertimeAttendanceOptions: async () => {
      refreshes++
      return { entries: [], editingEntries: { application: entry }, cutoff: null }
    },
    fetchMyOvertimeApplications: async () => [application],
    updateOvertimeApplication: async (id, payload) => {
      assert.equal(id, application.id)
      assert.equal(payload.requested_minutes, 60)
      updates++
      return application
    },
  })
  assert.equal(find(page.render(), (node) => node.type === 'select').props.children[1].length, 0)
  find(page.render(), (node) => node.type === 'button' && node.props.children === 'Edit').props.onClick()
  const tree = page.render()
  assert.equal(find(tree, (node) => node.type === 'select').props.value, 'attendance')
  const typeSelect = find(tree, (node) => node.type === 'select' && node.props.value === 'REGULAR_OVERTIME')
  assert.equal(typeSelect.props.children[1][0].props.disabled, false)
  assert.equal(typeSelect.props.children[1][1].props.disabled, true)
  await find(tree, (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
  await flush()
  assert.equal(updates, 1)
  assert.equal(refreshes, 2)
  assert.equal(find(page.render(), (node) => node.type === 'select').props.children[1].length, 0)
})

test('web trusts server availability and refreshes it after a new filing', async () => {
  let refreshes = 0
  const page = await createPage({
    fetchOvertimeAttendanceOptions: async () => ({
      entries: refreshes++ === 0 ? [entry] : [], editingEntries: {}, cutoff: null,
    }),
    fetchMyOvertimeApplications: async () => [],
    submitOvertimeApplication: async () => application,
  })
  find(page.render(), (node) => node.type === 'select').props.onChange({ target: { value: 'attendance' } })
  const tree = page.render()
  find(tree, (node) => node.type === 'textarea' && node.props.required).props.onChange({ target: { value: 'Finish work' } })
  find(tree, (node) => typeof node.props.onChange === 'function' && node.props.label === 'Requested start')
    .props.onChange('2026-10-12T17:00:00')
  find(tree, (node) => typeof node.props.onChange === 'function' && node.props.label === 'Requested end')
    .props.onChange('2026-10-12T18:00:00')
  await find(page.render(), (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
  await flush()
  assert.equal(refreshes, 2)
  assert.equal(find(page.render(), (node) => node.type === 'select').props.children[1].length, 0)
})

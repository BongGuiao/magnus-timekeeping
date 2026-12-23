const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const ts = require('typescript')
const React = require('react')
const { renderToStaticMarkup } = require('react-dom/server')

function panel(employeeCode, api = {}) {
  const source = readFileSync(join(__dirname, '..', 'src', 'features', 'attendance', 'OfflineAttendanceReviewPanel.tsx'), 'utf8')
  const code = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  }).outputText
  const event = {
    event_id: 'event-1', employee_code: employeeCode, user_id: 'user-1', action: 'clock_out',
    sequence: 2,
    captured_at: '2026-12-03T09:00:00Z', received_at: '2026-12-03T09:01:00Z',
    payload: { device_uuid: 'phone', latitude: 0, longitude: 0, accuracy: 10 },
  }
  const moduleExports = {}
  let stateIndex = 0
  const states = [[event], true, false, null, {}, {}, null, '']
  runInNewContext(code, {
    exports: moduleExports,
    Error,
    require(name) {
      if (name === 'react') return { ...React, useState: () => {
        const index = stateIndex++
        return [states[index], (value) => { states[index] = typeof value === 'function' ? value(states[index]) : value }]
      } }
      if (name === '../../lib/offlineAttendanceApi') return api
      if (name.startsWith('../../lib/')) return {}
      return require(name)
    },
  })
  return () => {
    stateIndex = 0
    return moduleExports.default()
  }
}

function renderEvent(code) {
  return renderToStaticMarkup(panel(code)())
}

function find(tree, predicate) {
  if (!tree || typeof tree !== 'object') return null
  if (predicate(tree)) return tree
  for (const child of React.Children.toArray(tree.props?.children)) {
    const result = find(child, predicate)
    if (result) return result
  }
  return null
}

function fillApproval(render) {
  find(render(), (node) => node.type === 'textarea').props.onChange({ target: { value: 'Verified original punch' } })
  find(render(), (node) => node.props.type === 'checkbox').props.onChange({ target: { checked: true } })
}

test('review displays the employee code and preserves the user ID', () => {
  const html = renderEvent('EMP-001')
  assert.match(html, /Employee code: EMP-001/)
  assert.match(html, /Employee user ID: user-1/)
  assert.match(html, /Offline queue sequence: 2/)
  assert.match(html, /sorted by employee code, then punch date and time/)
  assert.match(html, /Search by employee code/)
})

test('review identifies an unavailable employee code', () => {
  assert.match(renderEvent(null), /Employee code: Unavailable/)
})

test('approval requires notes and time confirmation, then reports an applied punch', async () => {
  const calls = []
  const render = panel('EMP-001', { approveOfflineEvent: async (...args) => { calls.push(args) } })
  let button = find(render(), (node) => node.props.children === 'Approve and apply to attendance')
  assert.equal(button.props.disabled, true)
  fillApproval(render)
  button = find(render(), (node) => node.props.children === 'Approve and apply to attendance')
  assert.equal(button.props.disabled, false)
  button.props.onClick()
  await new Promise(setImmediate)
  assert.deepEqual(calls, [['event-1', 'Verified original punch']])
  const html = renderToStaticMarkup(render())
  assert.match(html, /approved and applied to attendance/)
  assert.doesNotMatch(html, /Employee code: EMP-001/)
})

test('failed approval keeps the event available and does not report success', async () => {
  const render = panel('EMP-001', { approveOfflineEvent: async () => { throw new Error('Payroll is locked.') } })
  fillApproval(render)
  find(render(), (node) => node.props.children === 'Approve and apply to attendance').props.onClick()
  await new Promise(setImmediate)
  const html = renderToStaticMarkup(render())
  assert.match(html, /Payroll is locked/)
  assert.match(html, /Employee code: EMP-001/)
  assert.doesNotMatch(html, /approved and applied to attendance/)
})

test('disapproval requires notes and verification and never calls approval', async () => {
  const calls = []
  const render = panel('EMP-001', {
    disapproveOfflineEvent: async (...args) => { calls.push(args) },
    approveOfflineEvent: async () => { assert.fail('Unexpected punch approval') },
  })
  let button = find(render(), (node) => node.props.children === 'Disapprove - do not apply')
  assert.equal(button.props.disabled, true)
  find(render(), (node) => node.type === 'textarea').props.onChange({ target: { value: 'Incorrect punch' } })
  button.props.onClick()
  await new Promise(setImmediate)
  assert.equal(calls.length, 0)
  find(render(), (node) => node.props.type === 'checkbox').props.onChange({ target: { checked: true } })
  button = find(render(), (node) => node.props.children === 'Disapprove - do not apply')
  assert.equal(button.props.disabled, false)
  button.props.onClick()
  await new Promise(setImmediate)
  assert.deepEqual(calls, [['event-1', 'Incorrect punch']])
  assert.match(renderToStaticMarkup(render()), /disapproved. No attendance punch was applied/)
})

test('failed disapproval leaves the event pending', async () => {
  const render = panel('EMP-001', { disapproveOfflineEvent: async () => { throw new Error('Try again') } })
  fillApproval(render)
  find(render(), (node) => node.props.children === 'Disapprove - do not apply').props.onClick()
  await new Promise(setImmediate)
  const html = renderToStaticMarkup(render())
  assert.match(html, /Try again/)
  assert.match(html, /Employee code: EMP-001/)
})

test('approval API sends confirmation and rejects responses without applied attendance', async () => {
  const source = readFileSync(join(__dirname, '..', 'src', 'lib', 'offlineAttendanceApi.ts'), 'utf8')
  const moduleExports = {}
  let result = { event_id: 'event-1', status: 'ACCEPTED', attendance_id: 'attendance-1' }
  let requested
  runInNewContext(ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText, {
    exports: moduleExports,
    require(name) {
      if (name === './apiClient') return { apiClient: { post: async (...args) => {
        requested = args
        return { data: { data: result } }
      } } }
      return require(name)
    },
  })
  await moduleExports.approveOfflineEvent('event-1', 'Verified')
  assert.equal(requested[0], '/attendance/offline/events/event-1/approve')
  assert.equal(requested[1].capture_time_confirmed, true)
  assert.equal(requested[1].notes, 'Verified')
  result = { ...result, attendance_id: null }
  await assert.rejects(moduleExports.approveOfflineEvent('event-1', 'Verified'), /did not confirm/)
  result = { event_id: 'event-1', status: 'REJECTED', attendance_id: null }
  await moduleExports.disapproveOfflineEvent('event-1', 'Incorrect punch')
  assert.equal(requested[0], '/attendance/offline/events/event-1/disapprove')
  assert.equal(requested[1].notes, 'Incorrect punch')
  result = { ...result, status: 'NEEDS_REVIEW' }
  await assert.rejects(moduleExports.disapproveOfflineEvent('event-1', 'Incorrect punch'), /did not confirm/)
})

test('review API sends the trimmed employee-code search', async () => {
  const source = readFileSync(join(__dirname, '..', 'src', 'lib', 'offlineAttendanceApi.ts'), 'utf8')
  const moduleExports = {}
  let requested
  runInNewContext(ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText, {
    exports: moduleExports,
    require(name) {
      if (name === './apiClient') return { apiClient: { get: async (...args) => {
        requested = args
        return { data: { data: [] } }
      } } }
      return require(name)
    },
  })
  await moduleExports.fetchOfflineReviewEvents('  EMP-001 ')
  assert.equal(requested[0], '/attendance/offline/events')
  assert.equal(requested[1].params.employee_code, 'EMP-001')
  assert.equal(requested[1].params.review, true)
})

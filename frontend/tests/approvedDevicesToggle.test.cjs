const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const React = require('react')
const { renderToStaticMarkup } = require('react-dom/server')
const { AxiosError } = require('axios')
const ts = require('typescript')

function load(file, imports, globals = {}) {
  const exports = {}
  const source = readFileSync(join(__dirname, '..', 'src', file), 'utf8')
  runInNewContext(ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  }).outputText, { exports, Error, require: (name) => imports[name] ?? require(name), ...globals })
  return exports
}

function harness(fetch, employeeId = 'employee-1', options = {}) {
  const cells = []
  const effects = []
  let hook = 0
  const component = load(join('components', 'dashboard', 'ApprovedDevicesToggle.tsx'), {
    react: {
      ...React,
      useState(initial) {
        const index = hook++
        if (!(index in cells)) cells[index] = initial
        return [cells[index], (value) => { cells[index] = typeof value === 'function' ? value(cells[index]) : value }]
      },
      useRef(initial) {
        const index = hook++
        if (!(index in cells)) cells[index] = { current: initial }
        return cells[index]
      },
      useEffect(effect, dependencies) {
        const index = hook++
        const prior = cells[index]
        if (!prior || dependencies.some((value, i) => value !== prior.dependencies[i])) {
          prior?.cleanup?.()
          effects.push(() => { cells[index] = { dependencies, cleanup: effect() } })
        }
      },
    },
    '../../lib/deviceApi': { fetchApprovedEmployeeDevices: fetch, reviewExistingDevice: options.review },
  }, { window: { confirm: options.confirm ?? (() => true) } }).default
  return {
    render() {
      hook = 0
      const tree = component({
        employeeId, employeeName: 'Test Employee', pendingDeviceId: 'pending-1',
        disabled: options.disabled ?? false, onBusyChange: options.onBusyChange ?? (() => {}),
      })
      while (effects.length) effects.shift()()
      return tree
    },
  }
}

function toggle(tree) {
  return React.Children.toArray(tree.props.children).find((child) => child.type === 'button')
}

function find(node, predicate) {
  if (!React.isValidElement(node)) return null
  if (predicate(node)) return node
  for (const child of React.Children.toArray(node.props.children)) {
    const result = find(child, predicate)
    if (result) return result
  }
  return null
}

function decision(tree, value) {
  find(tree, (node) => node.type === 'select').props.onChange({ target: { value } })
}

function save(tree) {
  return find(tree, (node) => node.type === 'button' && node.props.children === 'Save device decision')
}

const settle = () => new Promise(setImmediate)
const device = {
  id: 'device-1', device_uuid: 'phone-1', device_name: 'Work phone',
  platform: 'ANDROID', is_active: true, last_seen_at: null,
}

test('shows and hides the employee approved devices, refreshing each time it opens', async () => {
  const calls = []
  const view = harness(async (employeeId) => { calls.push(employeeId); return [device] })
  let tree = view.render()
  assert.equal(toggle(tree).props['aria-expanded'], false)
  assert.doesNotMatch(renderToStaticMarkup(tree), /Work phone/)
  toggle(tree).props.onClick()
  tree = view.render()
  assert.equal(toggle(tree).props['aria-expanded'], true)
  assert.match(renderToStaticMarkup(tree), /Loading approved devices/)
  await settle()
  tree = view.render()
  const html = renderToStaticMarkup(tree)
  assert.match(html, /Work phone/)
  assert.match(html, /ANDROID/)
  assert.match(html, /phone-1/)
  assert.match(html, /Last seen: Not recorded/)
  toggle(tree).props.onClick()
  tree = view.render()
  assert.doesNotMatch(renderToStaticMarkup(tree), /Work phone/)
  toggle(tree).props.onClick()
  view.render()
  await settle()
  assert.deepEqual(calls, ['employee-1', 'employee-1'])
})

test('distinguishes empty, inactive, missing employee, and failed results', async () => {
  for (const [result, expected] of [
    [[], /No approved devices for this employee/],
    [[{ ...device, is_active: false }], /Inactive/],
    [new Error('Server unavailable'), /Server unavailable/],
  ]) {
    const view = harness(async () => { if (result instanceof Error) throw result; return result })
    toggle(view.render()).props.onClick()
    view.render()
    await settle()
    const html = renderToStaticMarkup(view.render())
    assert.match(html, expected)
    if (result instanceof Error) assert.doesNotMatch(html, /No approved devices/)
  }
  const view = harness(() => { throw new Error('Must not fetch') }, null)
  toggle(view.render()).props.onClick()
  assert.match(renderToStaticMarkup(view.render()), /No employee is linked/)
})

test('a late response from a closed list cannot replace the reopened list', async () => {
  let resolveFirst
  let requests = 0
  const view = harness(() => {
    requests++
    return requests === 1
      ? new Promise((resolve) => { resolveFirst = resolve })
      : Promise.resolve([{ ...device, device_name: 'Current phone' }])
  })
  toggle(view.render()).props.onClick()
  let tree = view.render()
  toggle(tree).props.onClick()
  tree = view.render()
  toggle(tree).props.onClick()
  view.render()
  await settle()
  resolveFirst([device])
  await settle()
  const html = renderToStaticMarkup(view.render())
  assert.match(html, /Current phone/)
  assert.doesNotMatch(html, /Work phone/)
})

test('retaining a device records a server-verified decision', async () => {
  const calls = []
  const view = harness(async () => [device], 'employee-1', { review: async (...args) => { calls.push(args) } })
  toggle(view.render()).props.onClick()
  view.render()
  await settle()
  let tree = view.render()
  decision(tree, 'RETAIN')
  tree = view.render()
  save(tree).props.onClick()
  await settle()
  const html = renderToStaticMarkup(view.render())
  assert.match(html, /remains approved/)
  assert.match(html, /Work phone/)
  assert.deepEqual(calls, [['device-1', 'pending-1', 'RETAIN', undefined]])
  assert.match(html, /decision was recorded/)
})

test('revocation requires a reason and confirmation and removes only the revoked device', async () => {
  const calls = []
  let confirmed = false
  const other = { ...device, id: 'device-2', device_uuid: 'phone-2', device_name: 'Other phone' }
  const view = harness(async () => [device, other], 'employee-1', {
    confirm: () => confirmed,
    review: async (...args) => { calls.push(args) },
  })
  toggle(view.render()).props.onClick()
  view.render()
  await settle()
  let tree = view.render()
  decision(tree, 'REVOKE')
  tree = view.render()
  assert.equal(save(tree).props.disabled, true)
  find(tree, (node) => node.type === 'textarea').props.onChange({ target: { value: ' Lost phone ' } })
  tree = view.render()
  save(tree).props.onClick()
  await settle()
  assert.equal(calls.length, 0)
  confirmed = true
  save(view.render()).props.onClick()
  await settle()
  assert.deepEqual(calls, [['device-1', 'pending-1', 'REVOKE', 'Lost phone']])
  const html = renderToStaticMarkup(view.render())
  assert.match(html, /Attendance access revoked/)
  assert.match(html, /Other phone/)
  assert.doesNotMatch(html, /phone-1/)
})

test('failed or stale decisions keep the device and report the error', async () => {
  for (const choice of ['RETAIN', 'REVOKE']) {
    const view = harness(async () => [device], 'employee-1', {
      review: async () => { throw new Error('Device changed; refresh') },
    })
    toggle(view.render()).props.onClick()
    view.render()
    await settle()
    decision(view.render(), choice)
    let tree = view.render()
    if (choice === 'REVOKE') find(tree, (node) => node.type === 'textarea').props.onChange({ target: { value: 'Replaced' } })
    tree = view.render()
    save(tree).props.onClick()
    await settle()
    const html = renderToStaticMarkup(view.render())
    assert.match(html, /Work phone/)
    assert.match(html, /Device changed/)
    assert.doesNotMatch(html, /Attendance access revoked/)
  }
})

test('reports busy until the decision completes and prevents closing while saving', async () => {
  let resolve
  let requests = 0
  const busy = []
  const view = harness(async () => [device], 'employee-1', {
    review: () => { requests++; return new Promise((done) => { resolve = done }) },
    onBusyChange: (value) => busy.push(value),
  })
  toggle(view.render()).props.onClick()
  view.render()
  await settle()
  decision(view.render(), 'RETAIN')
  const button = save(view.render())
  button.props.onClick()
  button.props.onClick()
  assert.equal(requests, 1)
  assert.deepEqual(busy, [true])
  assert.equal(toggle(view.render()).props.disabled, true)
  resolve()
  await settle()
  assert.deepEqual(busy, [true, false])
  assert.equal(toggle(view.render()).props.disabled, false)
})

test('requests only approved devices for the selected employee and reports API failures', async () => {
  let request
  const api = load(join('lib', 'deviceApi.ts'), { './apiClient': { apiClient: {
    get: async (...args) => { request = args; return { data: { data: [device] } } },
  } } })
  assert.equal((await api.fetchApprovedEmployeeDevices('employee-1'))[0].id, 'device-1')
  assert.equal(request[0], '/devices/approved')
  assert.equal(request[1].params.employee_id, 'employee-1')
  const denied = load(join('lib', 'deviceApi.ts'), { './apiClient': { apiClient: {
    get: async () => { throw new AxiosError('Failed', undefined, undefined, undefined, { data: { detail: 'Access denied' } }) },
  } } })
  await assert.rejects(denied.fetchApprovedEmployeeDevices('employee-1'), /Access denied/)
})

test('pending device review rows include the toggle next to the save action', () => {
  const dashboard = readFileSync(join(__dirname, '..', 'src', 'pages', 'Dashboard.tsx'), 'utf8')
  assert.match(dashboard, /pendingDevices\.map\([\s\S]*?<ApprovedDevicesToggle[\s\S]*?pendingDeviceId=\{device\.id\}[\s\S]*?busyDeviceDecisions\.has\(device\.id\)[\s\S]*?saveDeviceReview\(device\.id\)/)
})

test('decision API verifies the server response', async () => {
  let body
  let result = { device_id: 'device-1', decision: 'RETAIN', registration_status: 'APPROVED' }
  const api = load(join('lib', 'deviceApi.ts'), { './apiClient': { apiClient: {
    post: async (url, payload) => { body = { url, payload }; return { data: { data: result } } },
  } } })
  await api.reviewExistingDevice('device-1', 'pending-1', 'RETAIN')
  assert.equal(body.url, '/devices/device-1/review-decision')
  assert.equal(body.payload.pending_device_id, 'pending-1')
  assert.equal(body.payload.decision, 'RETAIN')
  result = { ...result, registration_status: 'REVOKED' }
  await assert.rejects(api.reviewExistingDevice('device-1', 'pending-1', 'RETAIN'), /did not confirm/)
})

const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const ts = require('typescript')

function panel({ failFirst = false, canConfirm = true, approve = true, failConfirmation = false } = {}) {
  const states = [], refs = [], exports = {}
  const posts = []
  let stateIndex = 0, refIndex = 0, effect
  const rows = [
    { id: '1', employee_no: 'E1', employee_name: 'Jane Doe', issued_at: '2026-12-15T00:00:00Z', read_at: null, received_at: '2026-12-15T02:00:00Z', work_date: '2026-12-15', clock_in_at: '2026-12-15T03:00:00Z', clock_out_at: null, compliance_confirmed_at: null, can_confirm: true },
    { id: '2', employee_no: 'E2', employee_name: 'John Doe', issued_at: '2026-12-15T00:00:00Z', read_at: '2026-12-15T01:00:00Z', received_at: null, work_date: null, clock_in_at: null, clock_out_at: null, compliance_confirmed_at: null, can_confirm: true },
  ]
  const source = readFileSync(join(__dirname, '..', 'src', 'components', 'dashboard', 'ReturnToWorkNotices.tsx'), 'utf8')
  runInNewContext(ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX },
  }).outputText, {
    exports, window: { confirm: () => approve },
    require(name) {
      if (name === 'react') return {
        useState(initial) {
          const index = stateIndex++
          if (!(index in states)) states[index] = initial
          return [states[index], (value) => { states[index] = typeof value === 'function' ? value(states[index]) : value }]
        },
        useRef(initial) { return refs[refIndex++] ??= { current: initial } },
        useEffect(callback) { if (!effect) effect = callback },
      }
      if (name === 'react/jsx-runtime') return {
        jsx: (type, props) => ({ type, props }), jsxs: (type, props) => ({ type, props }),
      }
      if (name === '../../lib/apiClient') return { apiClient: {
        async get(path) {
          assert.equal(path, '/attendance/notices/return-to-work-monitoring')
          if (failFirst) { failFirst = false; throw new Error('Load failed') }
          return { data: { data: rows } }
        },
        async post(path) {
          posts.push(path)
          if (failConfirmation) throw new Error('Confirmation failed')
          return { data: { data: { compliance_confirmed_at: '2026-12-15T05:00:00Z' } } }
        },
      } }
      if (name === '../../lib/attendanceApi') return { getAttendanceErrorMessage: (error) => error.message }
      throw new Error(`Unexpected dependency: ${name}`)
    },
  })

  const render = () => { stateIndex = 0; refIndex = 0; return exports.default({ onClose() {}, canConfirm }) }
  const text = (node) => typeof node === 'string' || typeof node === 'number' ? String(node) : !node?.props ? '' : [node.props.children].flat(Infinity).map(text).join(' ')
  const find = (node, type) => !node?.props ? undefined : node.type === type ? node : [node.props.children].flat(Infinity).map((child) => find(child, type)).find(Boolean)
  const buttons = (node) => !node?.props ? [] : [
    ...(node.type === 'button' ? [node] : []),
    ...[node.props.children].flat(Infinity).flatMap(buttons),
  ]
  return { render, text, find, buttons, posts, mount() { render(); return effect() } }
}

test('shows acknowledgement and attendance, and filters by employee and receipt', async () => {
  const view = panel()
  const cleanup = view.mount()
  await new Promise((resolve) => setImmediate(resolve))
  let tree = view.render()
  assert.match(view.text(tree), /Jane Doe/)
  assert.match(view.text(tree), /Acknowledged/)
  assert.match(view.text(tree), /No clock-out recorded/)
  assert.match(view.text(tree), /Read, not acknowledged/)
  view.find(tree, 'select').props.onChange({ target: { value: 'pending' } })
  tree = view.render()
  assert.doesNotMatch(view.text(tree), /Jane Doe/)
  assert.match(view.text(tree), /John Doe/)
  view.find(tree, 'input').props.onChange({ target: { value: 'E1' } })
  assert.match(view.text(view.render()), /No matching return-to-work notices/)
  cleanup()
})

test('shows load errors and can retry', async () => {
  const view = panel({ failFirst: true })
  const cleanup = view.mount()
  await new Promise((resolve) => setImmediate(resolve))
  const tree = view.render()
  assert.match(view.text(tree), /Load failed/)
  const findRetry = (node) => !node?.props ? undefined
    : node.type === 'button' && view.text(node) === 'Retry' ? node
      : [node.props.children].flat(Infinity).map(findRetry).find(Boolean)
  findRetry(tree).props.onClick()
  await new Promise((resolve) => setImmediate(resolve))
  assert.match(view.text(view.render()), /Jane Doe/)
  cleanup()
})

test('only HR can confirm acknowledged notices and the confirmation is irreversible', async () => {
  const hr = panel()
  const cleanup = hr.mount()
  await new Promise((resolve) => setImmediate(resolve))
  let buttons = hr.buttons(hr.render()).filter((button) => hr.text(button) === 'Confirm compliance')
  assert.equal(buttons.length, 2)
  assert.equal(buttons[0].props.disabled, false)
  assert.equal(buttons[1].props.disabled, true)
  buttons[0].props.onClick()
  await new Promise((resolve) => setImmediate(resolve))
  assert.equal(hr.posts[0], '/attendance/notices/return-to-work-monitoring/1/confirm-compliance')
  assert.match(hr.text(hr.render()), /Confirmed/)
  buttons = hr.buttons(hr.render()).filter((button) => hr.text(button) === 'Confirm compliance')
  assert.equal(buttons.length, 1)
  cleanup()

  const supervisor = panel({ canConfirm: false })
  const stop = supervisor.mount()
  await new Promise((resolve) => setImmediate(resolve))
  assert.doesNotMatch(supervisor.text(supervisor.render()), /Confirm compliance/)
  assert.match(supervisor.text(supervisor.render()), /Awaiting HR confirmation/)
  stop()
})

test('cancelled or failed confirmation does not hide the notice', async () => {
  for (const options of [{ approve: false }, { failConfirmation: true }]) {
    const hr = panel(options)
    const cleanup = hr.mount()
    await new Promise((resolve) => setImmediate(resolve))
    hr.buttons(hr.render()).find((button) => hr.text(button) === 'Confirm compliance').props.onClick()
    await new Promise((resolve) => setImmediate(resolve))
    assert.match(hr.text(hr.render()), /Jane Doe/)
    if (options.approve === false) assert.equal(hr.posts.length, 0)
    else assert.match(hr.text(hr.render()), /Confirmation failed/)
    cleanup()
  }
})

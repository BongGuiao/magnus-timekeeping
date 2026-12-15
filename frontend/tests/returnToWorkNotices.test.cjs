const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const ts = require('typescript')

function panel({ failFirst = false } = {}) {
  const states = [], refs = [], exports = {}
  let stateIndex = 0, refIndex = 0, effect
  const rows = [
    { id: '1', employee_no: 'E1', employee_name: 'Jane Doe', issued_at: '2026-12-15T00:00:00Z', read_at: null, received_at: '2026-12-15T02:00:00Z', work_date: '2026-12-15', clock_in_at: '2026-12-15T03:00:00Z', clock_out_at: null },
    { id: '2', employee_no: 'E2', employee_name: 'John Doe', issued_at: '2026-12-15T00:00:00Z', read_at: '2026-12-15T01:00:00Z', received_at: null, work_date: null, clock_in_at: null, clock_out_at: null },
  ]
  const source = readFileSync(join(__dirname, '..', 'src', 'components', 'dashboard', 'ReturnToWorkNotices.tsx'), 'utf8')
  runInNewContext(ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX },
  }).outputText, {
    exports,
    require(name) {
      if (name === 'react') return {
        useState(initial) {
          const index = stateIndex++
          if (!(index in states)) states[index] = initial
          return [states[index], (value) => { states[index] = value }]
        },
        useRef(initial) { return refs[refIndex++] ??= { current: initial } },
        useEffect(callback) { if (!effect) effect = callback },
      }
      if (name === 'react/jsx-runtime') return {
        jsx: (type, props) => ({ type, props }), jsxs: (type, props) => ({ type, props }),
      }
      if (name === '../../lib/apiClient') return { apiClient: { async get(path) {
        assert.equal(path, '/attendance/notices/return-to-work-monitoring')
        if (failFirst) { failFirst = false; throw new Error('Load failed') }
        return { data: { data: rows } }
      } } }
      if (name === '../../lib/attendanceApi') return { getAttendanceErrorMessage: (error) => error.message }
      throw new Error(`Unexpected dependency: ${name}`)
    },
  })

  const render = () => { stateIndex = 0; refIndex = 0; return exports.default({ onClose() {} }) }
  const text = (node) => typeof node === 'string' || typeof node === 'number' ? String(node) : !node?.props ? '' : [node.props.children].flat(Infinity).map(text).join(' ')
  const find = (node, type) => !node?.props ? undefined : node.type === type ? node : [node.props.children].flat(Infinity).map((child) => find(child, type)).find(Boolean)
  return { render, text, find, mount() { render(); return effect() } }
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

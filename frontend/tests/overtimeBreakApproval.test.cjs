const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const React = require('react')
const { renderToStaticMarkup } = require('react-dom/server')
const ts = require('typescript')

function find(node, predicate) {
  if (!node || typeof node !== 'object') return null
  if (predicate(node)) return node
  for (const child of React.Children.toArray(node.props?.children)) {
    const result = find(child, predicate)
    if (result) return result
  }
  return null
}

test('approval shows payable time and requires a reason to waive the break', () => {
  const source = readFileSync(join(__dirname, '..', 'src', 'components', 'dashboard', 'OvertimeApprovalsPanel.tsx'), 'utf8')
  const code = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  }).outputText
  const exports = {}
  const states = []
  let index = 0
  runInNewContext(code, {
    exports,
    require(name) {
      if (name === 'react') return { ...React, useState: (initial) => {
        const key = index++
        if (!(key in states)) states[key] = initial
        return [states[key], (value) => { states[key] = typeof value === 'function' ? value(states[key]) : value }]
      } }
      if (name === '../common/AttendanceDeadlines') return () => null
      return require(name)
    },
  })
  const calls = []
  const request = {
    id: 'one', employee_name: 'Employee', employee_code: '1', attendance_date: '2026-12-29',
    application_no: 'OT-1', overtime_type: 'REGULAR_OVERTIME', reason: 'Work',
    requested_minutes: 315, potential_ot_minutes: 315,
    break_preview: { deduction_minutes: 60, already_deducted: false, fallback_used: true, schedule_date: null },
  }
  const render = () => {
    index = 0
    return exports.default({ requests: [request], isLoading: false, error: null, savingId: null,
      onDecision: (...args) => { calls.push(args) } })
  }
  let tree = render()
  assert.match(renderToStaticMarkup(tree), /Payable: 4h 15m/)
  find(tree, (node) => node.props.type === 'checkbox').props.onChange({ target: { checked: true } })
  tree = render()
  assert.match(renderToStaticMarkup(tree), /Payable: 5h 15m/)
  assert.equal(find(tree, (node) => node.props.children === 'Approve amount').props.disabled, true)
  const fields = []
  const collect = (node) => {
    if (!node || typeof node !== 'object') return
    if (node.type === 'textarea') fields.push(node)
    React.Children.toArray(node.props?.children).forEach(collect)
  }
  collect(tree)
  fields[0].props.onChange({ target: { value: 'Emergency call' } })
  tree = render()
  const button = find(tree, (node) => node.props.children === 'Approve amount')
  assert.equal(button.props.disabled, false)
  button.props.onClick()
  assert.deepEqual(calls, [['one', 'APPROVED', 315, undefined, true, 'Emergency call', 60]])
})

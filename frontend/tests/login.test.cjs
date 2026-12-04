const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const ts = require('typescript')
const React = require('react')

function find(node, predicate) {
  if (!node || typeof node !== 'object') return undefined
  if (predicate(node)) return node
  for (const child of React.Children.toArray(node.props?.children)) {
    const result = find(child, predicate)
    if (result) return result
  }
}

test('login eye button toggles masking without changing credentials or submitting the form', () => {
  const states = []
  let stateIndex = 0
  let password = ''
  let submissions = 0
  const exports = {}
  runInNewContext(ts.transpileModule(readFileSync(join(__dirname, '..', 'src', 'pages', 'Login.tsx'), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX },
  }).outputText, {
    exports,
    require(name) {
      if (name === 'react') return {
        useState(initial) {
          const index = stateIndex++
          if (!(index in states)) states[index] = initial
          return [states[index], (value) => { states[index] = typeof value === 'function' ? value(states[index]) : value }]
        },
      }
      if (name === '../hooks/useLogin') return { useLogin: () => ({
        identifier: 'TEST-001', password, setIdentifier() {},
        setPassword(value) { password = value },
        isSubmitting: false, error: 'Example login error',
        submit() { submissions++ },
      }) }
      return require(name)
    },
  })
  const render = () => { stateIndex = 0; return exports.default({}) }
  const input = (tree) => find(tree, (node) => node.props.id === 'password')
  const toggle = (tree) => find(tree, (node) => node.props['aria-controls'] === 'password')
  let tree = render()
  assert.equal(input(tree).props.type, 'password')
  input(tree).props.onChange({ target: { value: 'Synthetic!Password' } })
  for (const visible of [true, false]) {
    assert.equal(toggle(tree).props.type, 'button')
    toggle(tree).props.onClick()
    tree = render()
    assert.equal(input(tree).props.type, visible ? 'text' : 'password')
    assert.equal(input(tree).props.value, 'Synthetic!Password')
    assert.equal(input(tree).props.autoComplete, 'current-password')
    assert.equal(toggle(tree).props['aria-label'], visible ? 'Hide password' : 'Show password')
    assert.equal(toggle(tree).props['aria-pressed'], visible)
    assert.ok(find(tree, (node) => node.props.children === 'Example login error'))
  }
  assert.equal(submissions, 0)
  find(tree, (node) => node.type === 'form').props.onSubmit()
  assert.equal(submissions, 1)
})

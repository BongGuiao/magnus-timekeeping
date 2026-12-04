const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const ts = require('typescript')
const React = require('react')
const { renderToStaticMarkup } = require('react-dom/server')

function renderEvent(employeeCode) {
  const source = readFileSync(join(__dirname, '..', 'src', 'features', 'attendance', 'OfflineAttendanceReviewPanel.tsx'), 'utf8')
  const code = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  }).outputText
  const event = {
    event_id: 'event-1', employee_code: employeeCode, user_id: 'user-1', action: 'clock_out',
    captured_at: '2026-12-03T09:00:00Z', received_at: '2026-12-03T09:01:00Z',
    payload: { device_uuid: 'phone', latitude: 0, longitude: 0, accuracy: 10 },
  }
  const moduleExports = {}
  let stateIndex = 0
  runInNewContext(code, {
    exports: moduleExports,
    require(name) {
      if (name === 'react') return { ...React, useState: (initial) => [stateIndex++ === 0 ? [event] : initial, () => {}] }
      if (name.startsWith('../../lib/')) return {}
      return require(name)
    },
  })
  return renderToStaticMarkup(React.createElement(moduleExports.default))
}

test('review displays the employee code and preserves the user ID', () => {
  const html = renderEvent('EMP-001')
  assert.match(html, /Employee code: EMP-001/)
  assert.match(html, /Employee user ID: user-1/)
})

test('review identifies an unavailable employee code', () => {
  assert.match(renderEvent(null), /Employee code: Unavailable/)
})

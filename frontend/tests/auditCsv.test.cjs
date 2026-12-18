const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const ts = require('typescript')

class AxiosError extends Error {
  constructor(data) { super('Request failed'); this.response = { data } }
}

function setup(get) {
  const events = []
  const exports = {}
  const code = ts.transpileModule(readFileSync(join(__dirname, '..', 'src', 'lib', 'auditCsv.ts'), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText
  const anchor = { click: () => events.push('click'), remove: () => events.push('remove') }
  runInNewContext(code, {
    exports, Blob, Error, SyntaxError,
    require(name) {
      if (name === 'axios') return { AxiosError }
      if (name === './apiClient') return { apiClient: { get } }
      throw new Error(`Unexpected import: ${name}`)
    },
    URL: { createObjectURL: () => 'blob:test', revokeObjectURL: () => events.push('revoke') },
    document: { createElement: () => anchor, body: { appendChild: () => events.push('append') } },
    window: { setTimeout: (callback) => callback() },
  })
  return { download: exports.downloadAuditCsv, events, anchor }
}

test('CSV download uses server blob and cleans up browser resources', async () => {
  let received
  const harness = setup(async (...args) => {
    received = args
    return { data: new Blob(['csv']), headers: { 'content-type': 'text/csv; charset=utf-8' } }
  })
  await harness.download('/export', { month: '2026-12' }, 'audit.csv')
  assert.equal(received[1].responseType, 'blob')
  assert.equal(harness.anchor.download, 'audit.csv')
  assert.deepEqual(harness.events, ['append', 'click', 'remove', 'revoke'])
})

test('non-CSV responses and backend denials never create a successful download', async () => {
  const invalid = setup(async () => ({ data: new Blob(['html']), headers: { 'content-type': 'text/html' } }))
  await assert.rejects(() => invalid.download('/export', {}, 'audit.csv'), /did not return a CSV/)
  assert.equal(invalid.events.length, 0)
  const denied = setup(async () => { throw new AxiosError(new Blob([JSON.stringify({ detail: 'AUDITOR access is required.' })])) })
  await assert.rejects(() => denied.download('/export', {}, 'audit.csv'), /AUDITOR access is required/)
  assert.equal(denied.events.length, 0)
})

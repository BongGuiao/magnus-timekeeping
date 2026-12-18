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

function text(node) {
  if (Array.isArray(node)) return node.map(text).join('')
  if (node && typeof node === 'object') return text(node.props?.children)
  return typeof node === 'string' || typeof node === 'number' ? String(node) : ''
}

const flush = () => new Promise((resolve) => setImmediate(resolve))
const item = {
  id: 'application-id', resource_type: 'official_business_request', category: 'OB',
  category_label: 'Official business', reference: 'OB-TEST', company_code: 'TEST',
  employee_code: 'TEST-EMP', employee_name: 'Synthetic employee', status: 'APPROVED',
  created_at: '2026-12-18T00:00:00Z', submitted_at: null, submission_time_known: false,
  work_from: '2026-12-18', work_to: '2026-12-18', decision_at: null, decision_by: null,
  assigned_reviewer: null, history_started_at: null, status_recorded_at: null, reason: 'Client visit',
}
const report = {
  month: '2026-12', basis: 'SUBMISSION', companies: ['TEST'],
  summary: { total: 27, pending: 5, approved: 20, rejected: 2, cancelled: 0, other: 0,
    average_decision_hours: null, turnaround_samples: 0, submission_time_missing: 1 },
  categories: [{ category: 'OB', label: 'Official business', total: 27, pending: 5, approved: 20, rejected: 2, cancelled: 0, other: 0 }],
  items: [item], filtered_count: 27, page: 1, page_size: 25,
}

function createPage(api) {
  const states = []
  const refs = []
  let cursor = 0
  let refCursor = 0
  const jsx = (type, props) => ({ type, props })
  const Page = load(join('pages', 'ApplicationAudit.tsx'), {
    react: {
      useState(initial) {
        const key = cursor++
        if (!(key in states)) states[key] = typeof initial === 'function' ? initial() : initial
        return [states[key], (value) => { states[key] = typeof value === 'function' ? value(states[key]) : value }]
      },
      useRef(initial) {
        const key = refCursor++
        if (!(key in refs)) refs[key] = { current: initial }
        return refs[key]
      },
      useEffect() {},
    },
    'react/jsx-runtime': { jsx, jsxs: jsx },
    '../components/dashboard/TopNav': {},
    '../components/common/SortHeader': { default: 'SortHeader' },
    '../hooks/useLogout': { useLogout: () => ({ logout() {} }) },
    '../lib/officialBusinessApi': { formatManilaDateTime: (value) => value },
    '../lib/applicationAuditApi': {
      fetchApplicationAudit: async () => report,
      fetchApplicationAuditDetail: async () => ({
        application: item, created_by: null, fields: [], review_remarks: null,
        history_complete: false, events: [],
      }),
      ...api,
    },
  }).default
  return {
    render() {
      cursor = 0
      refCursor = 0
      return Page({ employeeName: 'Synthetic auditor' })
    },
  }
}

test('application analytics uses month/category filters without a company selector and trusts backend totals', async () => {
  let received
  const page = createPage({ fetchApplicationAudit: async (...args) => { received = args; return report } })
  let tree = page.render()
  assert.equal(find(tree, (node) => node.type === 'label' && text(node).startsWith('Company')), undefined)
  find(tree, (node) => node.type === 'input' && node.props.type === 'month').props.onChange({ target: { value: '2026-12' } })
  tree = page.render()
  find(tree, (node) => node.type === 'select' && node.props.value === 'ALL').props.onChange({ target: { value: 'OB' } })
  tree = page.render()
  find(tree, (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
  await flush()
  tree = page.render()
  assert.equal(received[0].month, '2026-12')
  assert.equal(received[0].category, 'OB')
  assert.equal(received[0].basis, 'SUBMISSION')
  assert.equal('companyId' in received[0], false)
  assert.ok(find(tree, (node) => node.type === 'button' && text(node) === 'All applications27'))
  assert.ok(find(tree, (node) => node.type === 'p' && text(node) === 'Submission not recorded'))
  assert.ok(find(tree, (node) => node.type === 'p' && text(node) === 'Not available'))
  find(tree, (node) => node.type === 'button' && text(node) === 'Pending5').props.onClick()
  await flush()
  assert.equal(received[1], 'PENDING')
})

test('application history clearly shows incomplete historical evidence and recorded actor/reason', async () => {
  const page = createPage({ fetchApplicationAuditDetail: async () => ({
    application: item, created_by: null, fields: [{ label: 'Business purpose', value: 'Client visit', kind: 'text' }],
    review_remarks: null, history_complete: false,
    events: [{ id: 1, action: 'APPROVED', at: '2026-12-18T02:00:00Z', actor: 'Synthetic reviewer', actor_code: 'TEST-REVIEWER',
      previous_status: 'PENDING', status: 'APPROVED', reason: 'Verified assignment', changes: [] }],
  }) })
  find(page.render(), (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
  await flush()
  find(page.render(), (node) => node.type === 'button' && text(node) === 'View history').props.onClick()
  await flush()
  const dialog = find(page.render(), (node) => node.type === 'dialog')
  assert.equal(dialog.props['aria-labelledby'], 'application-history-title')
  const content = text(dialog)
  assert.ok(content.includes('Earlier actions may not have been recorded'))
  assert.ok(content.includes('Synthetic reviewer'))
  assert.ok(content.includes('Verified assignment'))
  assert.ok(content.includes('Business purposeClient visit'))
})

test('closing history while loading prevents a late response from reopening it', async () => {
  let resolveDetail
  const page = createPage({ fetchApplicationAuditDetail: () => new Promise((resolve) => { resolveDetail = resolve }) })
  find(page.render(), (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
  await flush()
  find(page.render(), (node) => node.type === 'button' && text(node) === 'View history').props.onClick()
  let dialog = find(page.render(), (node) => node.type === 'dialog')
  assert.ok(text(dialog).includes('Loading application history...'))
  assert.ok(text(dialog).includes('OB-TEST'))
  let prevented = false
  dialog.props.onKeyDown({ key: 'Escape', preventDefault() { prevented = true } })
  resolveDetail({ application: item, created_by: null, fields: [], review_remarks: null, history_complete: false, events: [] })
  await flush()
  dialog = find(page.render(), (node) => node.type === 'dialog')
  assert.equal(prevented, true)
  assert.equal(dialog.props.children, null)
  assert.ok(find(page.render(), (node) => node.type === 'button' && text(node) === 'All applications27'))
})

test('history failures appear inside the dismissible dialog without clearing the report', async () => {
  const page = createPage({ fetchApplicationAuditDetail: async () => { throw new Error('History access denied.') } })
  find(page.render(), (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
  await flush()
  find(page.render(), (node) => node.type === 'button' && text(node) === 'View history').props.onClick()
  await flush()
  const dialog = find(page.render(), (node) => node.type === 'dialog')
  assert.equal(find(dialog, (node) => node.props.role === 'alert').props.children, 'History access denied.')
  find(dialog, (node) => node.type === 'button' && text(node) === 'Close history').props.onClick()
  assert.equal(find(page.render(), (node) => node.type === 'dialog').props.children, null)
  assert.ok(find(page.render(), (node) => node.type === 'button' && text(node) === 'All applications27'))
})

test('backend access or setup errors are shown instead of a successful empty report', async () => {
  const page = createPage({ fetchApplicationAudit: async () => { throw new Error('Application audit is not configured.') } })
  find(page.render(), (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
  await flush()
  const tree = page.render()
  assert.equal(find(tree, (node) => node.props.role === 'alert').props.children, 'Application audit is not configured.')
  assert.equal(find(tree, (node) => node.type === 'table'), undefined)
})

test('application audit API never accepts a caller-selected company', async () => {
  let request
  const api = load(join('lib', 'applicationAuditApi.ts'), {
    './auditCsv': {},
    './attendanceApi': { getAttendanceErrorMessage: (error) => error.message },
    './apiClient': { apiClient: { get: async (...args) => { request = args; return { data: { data: report } } } } },
  })
  assert.equal(await api.fetchApplicationAudit({
    month: '2026-12', category: 'ALL', basis: 'WORK', employeeCode: ' TEST-EMP ', reviewerCode: '',
  }, 'PENDING', 2), report)
  assert.equal(request[0], '/attendance/audit/applications')
  assert.equal(request[1].params.employee_code, 'TEST-EMP')
  assert.equal(request[1].params.application_status, 'PENDING')
  assert.equal(request[1].params.page, 2)
  assert.equal('company_id' in request[1].params, false)
})

test('application sorting resets pagination, persists across pages and exports applied filters and status', async () => {
  const calls = []
  let exported
  const page = createPage({
    fetchApplicationAudit: async (...args) => { calls.push(args); return { ...report, page: args[2] } },
    exportApplicationAudit: async (...args) => { exported = args },
  })
  find(page.render(), (node) => node.type === 'input' && node.props.type === 'month').props.onChange({ target: { value: '2026-12' } })
  find(page.render(), (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
  await flush()
  find(page.render(), (node) => node.type === 'button' && text(node) === 'Next').props.onClick()
  await flush()
  assert.equal(calls.at(-1)[2], 2)
  find(page.render(), (node) => node.type === 'input' && node.props.type === 'month').props.onChange({ target: { value: '2027-01' } })
  find(page.render(), (node) => node.props.label === 'Employee').props.onClick()
  await flush()
  assert.equal(calls.at(-1)[0].month, '2026-12')
  assert.equal(calls.at(-1)[2], 1)
  assert.equal(calls.at(-1)[3], 'employee_name')
  assert.equal(calls.at(-1)[4], 'asc')
  find(page.render(), (node) => node.props.label === 'Employee').props.onClick()
  await flush()
  find(page.render(), (node) => node.type === 'button' && text(node) === 'Next').props.onClick()
  await flush()
  assert.equal(calls.at(-1)[2], 2)
  assert.equal(calls.at(-1)[4], 'desc')
  find(page.render(), (node) => node.type === 'button' && text(node) === 'Pending5').props.onClick()
  await flush()
  find(page.render(), (node) => node.props['aria-label'] === 'Export applications as CSV').props.onClick()
  await flush()
  assert.equal(exported[0].month, '2026-12')
  assert.equal(exported[1], 'PENDING')
  assert.equal(exported[2], 'employee_name')
  assert.equal(exported[3], 'desc')
})

test('application CSV API shares list filters and sort without paging', async () => {
  let request
  let download
  const api = load(join('lib', 'applicationAuditApi.ts'), {
    './attendanceApi': {},
    './apiClient': { apiClient: { get: async (...args) => { request = args; return { data: { data: report } } } } },
    './auditCsv': { downloadAuditCsv: async (...args) => { download = args } },
  })
  const filters = { month: '2026-12', category: 'OB', basis: 'DECISION', employeeCode: ' E-1 ', reviewerCode: ' R-1 ' }
  await api.fetchApplicationAudit(filters, 'APPROVED', 2, 'decision_at', 'desc')
  await api.exportApplicationAudit(filters, 'APPROVED', 'decision_at', 'desc')
  assert.equal(download[0], '/attendance/audit/applications/export')
  const { page, page_size, ...params } = request[1].params
  assert.equal(page, 2)
  assert.equal(page_size, 25)
  assert.deepEqual({ ...download[1] }, params)
  assert.equal(download[1].reviewer_code, 'R-1')
  assert.equal('company_id' in download[1], false)
})

test('category summary CSV uses applied filters, not pending edits or list status, and reports download errors', async () => {
  let exported
  let fail = false
  const page = createPage({
    exportApplicationCategories: async (filters) => {
      if (fail) throw new Error('Category export denied.')
      exported = filters
    },
  })
  find(page.render(), (node) => node.type === 'input' && node.props.type === 'month').props.onChange({ target: { value: '2026-12' } })
  find(page.render(), (node) => node.type === 'form').props.onSubmit({ preventDefault() {} })
  await flush()
  find(page.render(), (node) => node.type === 'button' && text(node) === 'Pending5').props.onClick()
  await flush()
  find(page.render(), (node) => node.type === 'input' && node.props.type === 'month').props.onChange({ target: { value: '2027-01' } })
  find(page.render(), (node) => node.props['aria-label'] === 'Export filing category summary as CSV').props.onClick()
  assert.equal(find(page.render(), (node) => node.props['aria-label'] === 'Export filing category summary as CSV').props.children, 'Exporting...')
  await flush()
  assert.equal(exported.month, '2026-12')
  assert.equal(exported.category, 'ALL')
  assert.equal('status' in exported, false)
  fail = true
  find(page.render(), (node) => node.props['aria-label'] === 'Export filing category summary as CSV').props.onClick()
  await flush()
  assert.equal(find(page.render(), (node) => node.props.role === 'alert').props.children, 'Category export denied.')
  assert.ok(find(page.render(), (node) => node.type === 'h2' && text(node) === 'By filing category'))
})

test('category summary API exports only report filters, without paging, sorting, status or company inputs', async () => {
  let download
  const api = load(join('lib', 'applicationAuditApi.ts'), {
    './attendanceApi': {},
    './apiClient': {},
    './auditCsv': { downloadAuditCsv: async (...args) => { download = args } },
  })
  await api.exportApplicationCategories({
    month: '2026-12', category: 'ALL', basis: 'WORK', employeeCode: ' E-1 ', reviewerCode: ' R-1 ',
  })
  assert.equal(download[0], '/attendance/audit/applications/categories/export')
  assert.deepEqual({ ...download[1] }, {
    month: '2026-12', category: 'ALL', basis: 'WORK', employee_code: 'E-1', reviewer_code: 'R-1',
  })
  assert.equal(download[2], 'application-audit-categories-2026-12.csv')
})

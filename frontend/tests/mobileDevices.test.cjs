const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const ts = require('typescript')
const React = require('react')
const { renderToStaticMarkup } = require('react-dom/server')
const { AxiosError } = require('axios')

function load(file, imports = {}, globals = {}) {
  const exports = {}
  const source = readFileSync(join(__dirname, '..', 'src', file), 'utf8')
  runInNewContext(ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  }).outputText, { exports, Error, require: (name) => imports[name] ?? require(name), ...globals })
  return exports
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

const device = {
  id: 'phone-1', employee_no: 'TEST-001', employee_first_name: 'Test', employee_last_name: 'Employee',
  device_uuid: 'synthetic-phone', device_name: 'Work phone', platform: 'ANDROID', app_version: '1.0.1',
  registration_status: 'APPROVED', is_active: true, created_at: null, last_seen_at: null,
}

function page(api = {}, options = {}) {
  const states = [options.devices ?? [device], true, null, null, '', '', {}, null, 0]
  let stateIndex = 0, effect, confirmed = true, confirmations = 0
  const Page = load(join('pages', 'MobileDevices.tsx'), {
    react: {
      ...React,
      useEffect(callback) { effect = callback },
      useState() {
        const index = stateIndex++
        return [states[index], (value) => { states[index] = typeof value === 'function' ? value(states[index]) : value }]
      },
    },
    '../hooks/useLogout': { useLogout: () => ({ logout() {} }) },
    '../components/dashboard/TopNav': { __esModule: true, default: () => null },
    '../lib/deviceApi': { fetchRegisteredMobileDevices: async () => states[0], ...api },
  }, { window: { confirm() { confirmations++; return confirmed } } }).default
  const render = () => { stateIndex = 0; return Page({ employeeName: 'Admin' }) }
  render()
  return {
    render,
    load: async () => { effect(); await new Promise(setImmediate) },
    confirm(value) { confirmed = value },
    get confirmations() { return confirmations },
  }
}

test('list shows employee and device details, search, statuses and revocation history', async () => {
  const view = page({}, { devices: [device, { ...device, id: 'phone-2', employee_no: 'TEST-002', registration_status: 'REVOKED', revocation_reason: 'Lost', revoked_at: '2026-12-01T01:00:00Z' }] })
  await view.load()
  let html = renderToStaticMarkup(view.render())
  for (const text of ['TEST-001', 'Test Employee', 'synthetic-phone', 'ANDROID', '1.0.1', 'Lost']) assert.ok(html.includes(text), text)
  find(view.render(), (node) => node.props.type === 'search').props.onChange({ target: { value: 'TEST-002' } })
  html = renderToStaticMarkup(view.render())
  assert.ok(html.includes('TEST-002'))
  assert.ok(!html.includes('TEST-001'))
  find(view.render(), (node) => node.type === 'select').props.onChange({ target: { value: 'APPROVED' } })
  assert.match(renderToStaticMarkup(view.render()), /No devices match/)
})

test('revocation requires a reason and confirmation and preserves employee details on success', async () => {
  const calls = []
  const view = page({ revokeMobileDevice: async (...args) => {
    calls.push(args)
    return { id: device.id, registration_status: 'REVOKED', revoked_at: '2026-12-04T08:00:00Z', revocation_reason: 'Lost phone' }
  } })
  await view.load()
  assert.equal(find(view.render(), (node) => node.props.children === 'Revoke device').props.disabled, true)
  find(view.render(), (node) => node.type === 'textarea').props.onChange({ target: { value: '  Lost phone  ' } })
  view.confirm(false)
  find(view.render(), (node) => node.props.children === 'Revoke device').props.onClick()
  await new Promise(setImmediate)
  assert.equal(calls.length, 0)
  view.confirm(true)
  find(view.render(), (node) => node.props.children === 'Revoke device').props.onClick()
  await new Promise(setImmediate)
  assert.deepEqual(calls, [['phone-1', 'Lost phone']])
  const html = renderToStaticMarkup(view.render())
  assert.match(html, /Attendance access revoked/)
  assert.match(html, /TEST-001/)
  assert.match(html, /Lost phone/)
  assert.doesNotMatch(html, />Revoke device</)
})

test('failed revocation keeps the device and reason without reporting success', async () => {
  const view = page({ revokeMobileDevice: async () => { throw new Error('Permission denied') } })
  await view.load()
  find(view.render(), (node) => node.type === 'textarea').props.onChange({ target: { value: 'Lost phone' } })
  find(view.render(), (node) => node.props.children === 'Revoke device').props.onClick()
  await new Promise(setImmediate)
  const html = renderToStaticMarkup(view.render())
  assert.match(html, /Permission denied/)
  assert.match(html, /APPROVED/)
  assert.match(html, /Lost phone/)
  assert.doesNotMatch(html, /Attendance access revoked/)
})

test('failed list load does not report an empty successful list', async () => {
  const view = page({ fetchRegisteredMobileDevices: async () => { throw new Error('List unavailable') } }, { devices: [] })
  await view.load()
  const html = renderToStaticMarkup(view.render())
  assert.match(html, /List unavailable/)
  assert.doesNotMatch(html, /No registered mobile devices/)
})

test('API uses protected mobile endpoints and requires a confirmed revocation response', async () => {
  const requests = []
  let response = { ...device, registration_status: 'REVOKED', revoked_at: '2026-12-04T08:00:00Z' }
  const api = load(join('lib', 'deviceApi.ts'), { './apiClient': { apiClient: {
    get: async (url) => { requests.push(url); return { data: { data: [device] } } },
    post: async (...args) => { requests.push(args); return { data: { data: response } } },
  } } })
  assert.equal((await api.fetchRegisteredMobileDevices())[0].id, device.id)
  await api.revokeMobileDevice('phone-1', 'Lost')
  assert.equal(requests[0], '/devices/mobile')
  assert.equal(requests[1][0], '/devices/mobile/phone-1/revoke')
  assert.equal(requests[1][1].reason, 'Lost')
  for (const invalid of [{ ...response, id: 'other' }, { ...response, registration_status: 'APPROVED' }, { ...response, revoked_at: null }]) {
    response = invalid
    await assert.rejects(api.revokeMobileDevice('phone-1', 'Lost'), /did not confirm/)
  }
  const denied = load(join('lib', 'deviceApi.ts'), { './apiClient': { apiClient: {
    post: async () => { throw new AxiosError('Failed', undefined, undefined, undefined, { data: { detail: 'System Admin required' } }) },
  } } })
  await assert.rejects(denied.revokeMobileDevice('phone-1', 'Lost'), /System Admin required/)
})

test('navigation and restored App views restrict mobile devices to System Admins', () => {
  const nav = readFileSync(join(__dirname, '..', 'src', 'components', 'dashboard', 'TopNav.tsx'), 'utf8')
  assert.match(nav, /label: 'Registered Mobile Devices', view: 'mobile-devices', requiredRoleCode: 'SYSTEM_ADMIN'/)
  const app = readFileSync(join(__dirname, '..', 'src', 'App.tsx'), 'utf8')
  assert.match(app, /view === 'mobile-devices'[\s\S]*?return isSystemAdmin\(\)/)
})

test('Settings exposes mobile device management only to the supported System Admin role codes', () => {
  for (const roleCode of ['SYSTEM_ADMIN', 'SYSTEM_ADMINISTRATOR', 'HR_ADMIN', 'EMPLOYEE']) {
    const storage = {
      role: 'admin', role_codes: JSON.stringify([roleCode]), permission_codes: '[]',
    }
    const localStorage = { getItem: (key) => storage[key] ?? null }
    const roles = load(join('types', 'role.ts'), {}, { localStorage })
    const TopNav = load(join('components', 'dashboard', 'TopNav.tsx'), {
      './WorkspaceTabsContext': { useWorkspaceTabs: () => null },
      '../../lib/companyApi': {},
      '../../lib/settingsCsv': { isSettingsCsvView: () => false, SETTINGS_CSV_PERMISSIONS: {} },
      '../../hooks/useCompanySetupSelection': { useCompanySetupSelection: () => ({ companyId: '', selectCompany() {} }) },
      '../../types/role': roles,
    }, { localStorage }).default
    const html = renderToStaticMarkup(React.createElement(TopNav, { employeeName: 'Test', activeView: 'dashboard' }))
    assert.equal(html.includes('Registered Mobile Devices'), roleCode.startsWith('SYSTEM_ADMIN'), roleCode)
  }
})

const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const ts = require('typescript')

function loadModule(name = 'attendanceDetailCsv') {
  const source = readFileSync(
    join(__dirname, '..', 'src', 'lib', `${name}.ts`),
    'utf8',
  )
  const code = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022,
    },
  }).outputText
  const exports = {}
  runInNewContext(code, { exports, require: (path) => loadModule(path.replace('./', '')) })
  return exports
}

function record(overrides = {}) {
  return {
    attendance_id: 'attendance-1',
    is_merge_result: false,
    employee_no: 'EMP-0001',
    employee_name: 'Maria Santos',
    work_date: '2026-12-05',
    schedule_code: 'DAY',
    expected_clock_in_at: '2026-12-05T01:00:00Z',
    expected_clock_out_at: '2026-12-05T10:00:00Z',
    clock_in_at: '2026-12-05T01:05:00Z',
    clock_out_at: '2026-12-05T10:00:00Z',
    record_status: 'VALID',
    attendance_mode: 'PUNCH_REQUIRED',
    is_absent: false,
    work_type: 'REGULAR',
    day_type: 'REG',
    late_minutes: 5,
    undertime_minutes: 0,
    worked_minutes: 480,
    regular_overtime_minutes: 30,
    night_differential_minutes: 60,
    night_differential_overtime_minutes: 0,
    overtime_applications: [],
    leave_applications: [],
    official_business_requests: [],
    ...overrides,
  }
}

test('attendance detail CSV exports the filtered report values', () => {
  const { attendanceDetailCsv } = loadModule()
  const csv = attendanceDetailCsv([record()])
  assert.ok(csv.startsWith('\uFEFFWork date,Employee number'))
  assert.match(csv, /EMP-0001,Maria Santos/)
  assert.match(csv, /VALID,attendance-1,No,8\.00,0\.08,0\.00,0\.50,1\.00/)
})

test('attendance detail CSV rounds potential overtime down but keeps night differential exact', () => {
  const { attendanceDetailCsv } = loadModule()
  const csv = attendanceDetailCsv([record({
    regular_overtime_minutes: 62, night_differential_minutes: 64, night_differential_overtime_minutes: 14,
  })])
  assert.match(csv, /,1\.00,1\.07,0\.00,0\.00,/)
})

test('attendance detail CSV quotes commas and rejects spreadsheet formulas', () => {
  const { attendanceDetailCsv } = loadModule()
  assert.match(
    attendanceDetailCsv([record({ employee_name: 'Santos, Maria' })]),
    /"Santos, Maria"/,
  )
  assert.throws(
    () => attendanceDetailCsv([record({ employee_name: '=HYPERLINK("bad")' })]),
    /spreadsheet formula/,
  )
})

test('attendance detail filename uses the active report dates', () => {
  const { attendanceDetailFilename } = loadModule()
  assert.equal(
    attendanceDetailFilename('2026-12-01', '2026-12-15'),
    'attendance-detail-2026-12-01-2026-12-15.csv',
  )
})

const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')
const assert = require('node:assert/strict')
const test = require('node:test')
const ts = require('typescript')

function load(file, dependencies = {}) {
  const exports = {}
  const compiled = ts.transpileModule(readFileSync(join(__dirname, '..', 'src', file), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText
  runInNewContext(compiled, { exports, require: (name) => dependencies[name] ?? require(name) })
  return exports
}

// Values created inside the vm context have a different Array prototype.
const same = (actual, expected) => assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected)

const markdown = load(join('features', 'help', 'markdown.ts'))
const access = load(join('features', 'help', 'manualAccess.ts'), { './markdown': markdown })
const manualText = readFileSync(join(__dirname, '..', 'src', 'content', 'userManual.md'), 'utf8')

const sample = [
  '# Title',
  '',
  'Intro text.',
  '',
  '## Contents',
  '',
  '- 1. Start',
  '',
  '## 1. Start',
  'Start body',
  '### 1.1 Sign in',
  'Use your **password**.',
  '## 2. Employee self-service',
  '### 2.5 Apply for leave',
  'Leave body',
  '### 2.6a Apply for an early-out incentive',
  'Incentive body',
  '### 2.8 HR Admin regularization candidates',
  'HR body',
  '### 2.9 Return an approved leave application',
  'Return body',
  '## 3. Approver workflows',
  'Approver body',
  '## 15. Payroll',
  'Payroll intro',
  '### 15.1 Calculate',
  'Calc body',
  '### 15.3 View and print payslips',
  'Payslip body',
].join('\n')

test('splits the manual into numbered sections and drops the static Contents list', () => {
  const manual = access.parseManual(sample)
  assert.equal(manual.title, 'Title')
  assert.equal(manual.intro, 'Intro text.')
  same(manual.sections.map((section) => section.number), ['1', '2', '3', '15'])
  same(manual.sections[1].subsections.map((sub) => sub.number), ['2.5', '2.6a', '2.8', '2.9'])
  assert.equal(manual.sections[0].body, 'Start body')
  assert.equal(manual.sections[1].subsections[1].id, 'help-2-6a')
  assert.equal(access.findSectionId(manual, '15.3'), 'help-15-3')
  assert.ok(!JSON.stringify(manual).includes('- 1. Start'))
})

test('slugs are lowercase, stripped of markup and punctuation', () => {
  assert.equal(access.slugify('2.6a Apply for an **early-out** incentive!'), '2-6a-apply-for-an-early-out-incentive')
  assert.equal(access.sectionId('10.2'), 'help-10-2')
})

test('derives the audience from actual roles and permissions', () => {
  assert.equal(access.getHelpAudience({ roleCodes: ['EMPLOYEE'], permissions: ['leave.apply_own'] }), 'employee')
  assert.equal(access.getHelpAudience({ roleCodes: ['EMPLOYEE'], permissions: ['overtime.approve_team'] }), 'approver')
  assert.equal(access.getHelpAudience({ roleCodes: ['supervisor'], permissions: [] }), 'approver')
  assert.equal(access.getHelpAudience({ roleCodes: ['EMPLOYEE'], permissions: ['payroll.manage'] }), 'hr')
  assert.equal(access.getHelpAudience({ roleCodes: ['HR_ADMIN'], permissions: [] }), 'hr')
  assert.equal(access.getHelpAudience({ roleCodes: ['SYSTEM_ADMIN'], permissions: [] }), 'hr')
})

test('filters sections by audience', () => {
  const manual = access.parseManual(sample)
  const shape = (filtered) => filtered.sections.map((section) => [section.number, section.subsections.map((sub) => sub.number)])

  const employee = access.filterManualForAudience(manual, 'employee')
  same(shape(employee), [['1', ['1.1']], ['2', ['2.5', '2.6a']], ['15', ['15.3']]])
  assert.equal(employee.sections[2].body, '')
  assert.equal(employee.title, 'Title')

  const approver = access.filterManualForAudience(manual, 'approver')
  same(shape(approver), [['1', ['1.1']], ['2', ['2.5', '2.6a', '2.9']], ['3', []], ['15', ['15.3']]])

  assert.equal(access.filterManualForAudience(manual, 'hr'), manual)
  assert.equal(access.isSectionVisible('2.10', 'employee'), false)
  assert.equal(access.isSectionVisible('2.10', 'approver'), true)
  assert.equal(access.isSectionVisible('14', 'approver'), false)
  assert.equal(access.isSectionVisible('14', 'hr'), true)
})

test('searches headings and bodies case-insensitively', () => {
  const manual = access.parseManual(sample)
  const numbers = (sections) => sections.flatMap((section) => [section.number, ...section.subsections.map((sub) => sub.number)])
  same(numbers(access.searchManual(manual.sections, 'PASSWORD')), ['1', '1.1'])
  assert.equal(access.searchManual(manual.sections, 'PASSWORD')[0].body, '')
  same(numbers(access.searchManual(manual.sections, 'approver')), ['3'])
  same(numbers(access.searchManual(manual.sections, 'payslip')), ['15', '15.3'])
  same(access.searchManual(manual.sections, 'zzz-no-match'), [])
  assert.equal(access.searchManual(manual.sections, '  ').length, 4)
})

test('the bundled manual contains every deep-linked section', () => {
  const manual = access.parseManual(manualText)
  for (const number of ['1', '2.3', '2.5', '2.6', '2.6a', '2.9', '2.10', '3', '10.2', '13', '14', '15.1', '15.3']) {
    assert.ok(access.findSectionId(manual, number), `missing section ${number}`)
  }
  assert.equal(manual.sections.length, 18)
})

test('parses lists with continuation paragraphs, nested lists, tables and blockquotes without raw HTML', () => {
  const blocks = markdown.parseMarkdown([
    '1. First step',
    '',
    '   Continued paragraph.',
    '',
    '2. Second step',
    '    - Nested **bold**',
    '',
    '> Note `code`',
    '',
    '| A | B |',
    '| --- | --- |',
    '| <b>x</b> | 2 |',
  ].join('\n'))
  same(blocks.map((block) => block.type), ['list', 'blockquote', 'table'])
  assert.equal(blocks[0].items.length, 2)
  same(blocks[0].items[0].map((block) => block.type), ['paragraph', 'paragraph'])
  assert.equal(blocks[0].items[1][1].type, 'list')
  same(blocks[2].rows[0], ['<b>x</b>', '2'])
  same(markdown.parseInline('a **b** `c` *d*'), [
    { type: 'text', text: 'a ' },
    { type: 'strong', children: [{ type: 'text', text: 'b' }] },
    { type: 'text', text: ' ' },
    { type: 'code', text: 'c' },
    { type: 'text', text: ' ' },
    { type: 'em', children: [{ type: 'text', text: 'd' }] },
  ])
})

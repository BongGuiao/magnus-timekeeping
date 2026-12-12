import { stripInline } from './markdown'

export interface ManualSubsection {
  number: string
  title: string
  id: string
  body: string
}

export interface ManualSection {
  number: string
  title: string
  id: string
  body: string
  subsections: ManualSubsection[]
}

export interface ParsedManual {
  title: string
  intro: string
  sections: ManualSection[]
}

export type HelpAudience = 'employee' | 'approver' | 'hr'

export const APPROVER_PERMISSIONS = [
  'leave.approve_team',
  'overtime.approve_team',
  'official_business.approve_team',
  'attendance.approve_corrections_team',
  'incentive.approve_team',
  'attendance.read_team',
]

export const HR_PERMISSIONS = ['employees.manage', 'payroll.manage', 'attendance.read_org']
const HR_ROLE_CODES = ['HR_ADMIN', 'SYSTEM_ADMIN', 'SYSTEM_ADMINISTRATOR']

/** Sections (top-level "N" or subsection "N.M") visible to each audience below HR (HR sees everything). */
const EMPLOYEE_SECTIONS = ['1', '2', '15.3']
const EMPLOYEE_HIDDEN_SECTIONS = ['2.8', '2.9', '2.10']
const APPROVER_SECTIONS = [...EMPLOYEE_SECTIONS, '3', '2.9', '2.10']
const APPROVER_HIDDEN_SECTIONS = ['2.8']

export function slugify(text: string): string {
  return stripInline(text)
    .toLowerCase()
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
}

/** Stable anchor id derived from the section number, e.g. "2.6a" -> "help-2-6a". */
export function sectionId(number: string): string {
  return `help-${slugify(number)}`
}

const topHeadingPattern = /^##\s+(\d+)\.\s+(.*)$/
const subHeadingPattern = /^###\s+(\d+\.\d+[a-z]?)\.?\s+(.*)$/

export function parseManual(markdown: string): ParsedManual {
  const lines = markdown.replace(/\r\n?/g, '\n').split('\n')
  let title = ''
  const introLines: string[] = []
  const sections: ManualSection[] = []
  let currentSection: ManualSection | null = null
  let currentSubsection: ManualSubsection | null = null
  let bodyLines: string[] = []
  let skipping = false

  const flush = () => {
    const body = bodyLines.join('\n').trim()
    if (currentSubsection) currentSubsection.body = body
    else if (currentSection) currentSection.body = body
    bodyLines = []
  }

  for (const line of lines) {
    const top = topHeadingPattern.exec(line.trim())
    const sub = subHeadingPattern.exec(line.trim())
    if (top) {
      flush()
      skipping = false
      currentSubsection = null
      currentSection = { number: top[1], title: top[2].trim(), id: sectionId(top[1]), body: '', subsections: [] }
      sections.push(currentSection)
      continue
    }
    if (sub && currentSection && !skipping) {
      flush()
      currentSubsection = { number: sub[1], title: sub[2].trim(), id: sectionId(sub[1]), body: '' }
      currentSection.subsections.push(currentSubsection)
      continue
    }
    if (/^##\s+/.test(line.trim())) {
      // Unnumbered level-2 sections (e.g. the static "Contents" list) are replaced by the generated TOC.
      flush()
      skipping = true
      continue
    }
    if (skipping) continue
    if (!currentSection) {
      const titleMatch = /^#\s+(.*)$/.exec(line.trim())
      if (titleMatch && !title) title = titleMatch[1].trim()
      else introLines.push(line)
      continue
    }
    bodyLines.push(line)
  }
  flush()
  return { title, intro: introLines.join('\n').trim(), sections }
}

export interface HelpAccessInput {
  roleCodes: string[]
  permissions: string[]
}

export function getHelpAudience({ roleCodes, permissions }: HelpAccessInput): HelpAudience {
  const roles = roleCodes.map((roleCode) => roleCode.trim().toUpperCase())
  const granted = new Set(permissions)
  if (roles.some((role) => HR_ROLE_CODES.includes(role)) || HR_PERMISSIONS.some((code) => granted.has(code))) {
    return 'hr'
  }
  if (roles.includes('SUPERVISOR') || APPROVER_PERMISSIONS.some((code) => granted.has(code))) {
    return 'approver'
  }
  return 'employee'
}

function topNumber(number: string): string {
  return number.split('.')[0]
}

/** Whether a top-level section or subsection number is visible to the audience. */
export function isSectionVisible(number: string, audience: HelpAudience): boolean {
  if (audience === 'hr') return true
  const allowed = audience === 'approver' ? APPROVER_SECTIONS : EMPLOYEE_SECTIONS
  const hidden = audience === 'approver' ? APPROVER_HIDDEN_SECTIONS : EMPLOYEE_HIDDEN_SECTIONS
  if (number.includes('.')) {
    if (hidden.includes(number)) return false
    return allowed.includes(number) || allowed.includes(topNumber(number))
  }
  return allowed.includes(number) || allowed.some((entry) => entry.startsWith(`${number}.`))
}

export function filterManualForAudience(manual: ParsedManual, audience: HelpAudience): ParsedManual {
  if (audience === 'hr') return manual
  const allowed = audience === 'approver' ? APPROVER_SECTIONS : EMPLOYEE_SECTIONS
  const sections = manual.sections
    .filter((section) => isSectionVisible(section.number, audience))
    .map((section) => ({
      ...section,
      // A section shown only for specific subsections omits its general introduction.
      body: allowed.includes(section.number) ? section.body : '',
      subsections: section.subsections.filter((subsection) => isSectionVisible(subsection.number, audience)),
    }))
  return { ...manual, sections }
}

function matches(text: string, query: string): boolean {
  return stripInline(text).toLowerCase().includes(query)
}

/** Keeps sections/subsections whose heading or body contains the query (case-insensitive). */
export function searchManual(sections: ManualSection[], rawQuery: string): ManualSection[] {
  const query = rawQuery.trim().toLowerCase()
  if (!query) return sections
  return sections.flatMap((section) => {
    const headingMatches = matches(`${section.number}. ${section.title}`, query)
    if (headingMatches) return [section]
    const bodyMatches = matches(section.body, query)
    const subsections = section.subsections.filter(
      (subsection) => matches(`${subsection.number} ${subsection.title}`, query) || matches(subsection.body, query),
    )
    if (!bodyMatches && subsections.length === 0) return []
    return [{ ...section, body: bodyMatches ? section.body : '', subsections }]
  })
}

export function findSectionId(manual: ParsedManual, number: string): string | null {
  for (const section of manual.sections) {
    if (section.number === number) return section.id
    const subsection = section.subsections.find((entry) => entry.number === number)
    if (subsection) return subsection.id
  }
  return null
}

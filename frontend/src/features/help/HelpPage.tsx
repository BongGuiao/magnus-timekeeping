import { Fragment, useEffect, useMemo, useState, type ReactNode } from 'react'
import { BookOpen, Printer, Search } from 'lucide-react'
import TopNav from '../../components/dashboard/TopNav'
import type { NavView } from '../../components/dashboard/TopNav'
import { useLogout } from '../../hooks/useLogout'
import manualMarkdown from '../../content/userManual.md?raw'
import { parseInline, parseMarkdown, type InlineNode, type MarkdownBlock } from './markdown'
import {
  filterManualForAudience,
  findSectionId,
  parseManual,
  searchManual,
  type ManualSection,
} from './manualAccess'
import { getCurrentHelpAudience, HELP_SECTION_STORAGE_KEY } from './HelpLink'

interface Props {
  employeeName: string
  onNavigate?: (view: NavView) => void
  onLoggedOut?: () => void
}

const parsedManual = parseManual(manualMarkdown)

function renderInline(nodes: InlineNode[]): ReactNode {
  return nodes.map((node, index) => {
    if (node.type === 'text') return <Fragment key={index}>{node.text}</Fragment>
    if (node.type === 'code') {
      return <code key={index} className="rounded bg-slate-100 px-1 py-0.5 text-[0.85em] text-slate-800">{node.text}</code>
    }
    if (node.type === 'strong') return <strong key={index} className="font-semibold text-slate-900">{renderInline(node.children)}</strong>
    return <em key={index}>{renderInline(node.children)}</em>
  })
}

function Inline({ text }: { text: string }) {
  return <>{renderInline(parseInline(text))}</>
}

function Blocks({ blocks }: { blocks: MarkdownBlock[] }) {
  return (
    <>
      {blocks.map((block, index) => {
        switch (block.type) {
          case 'heading':
            return <h4 key={index} className="mt-4 text-sm font-bold text-slate-900"><Inline text={block.text} /></h4>
          case 'paragraph':
            return <p key={index} className="my-2 leading-relaxed"><Inline text={block.text} /></p>
          case 'rule':
            return <hr key={index} className="my-4 border-slate-200" />
          case 'blockquote':
            return (
              <blockquote key={index} className="my-3 rounded-r-lg border-l-4 border-amber-400 bg-amber-50 px-4 py-2 text-slate-700">
                <Blocks blocks={block.children} />
              </blockquote>
            )
          case 'table':
            return (
              <div key={index} className="my-3 overflow-x-auto">
                <table className="min-w-full border-collapse text-left text-sm">
                  <thead>
                    <tr>
                      {block.header.map((cell, cellIndex) => (
                        <th key={cellIndex} className="border border-slate-200 bg-slate-50 px-3 py-2 font-semibold text-slate-900"><Inline text={cell} /></th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {block.rows.map((row, rowIndex) => (
                      <tr key={rowIndex}>
                        {row.map((cell, cellIndex) => (
                          <td key={cellIndex} className="border border-slate-200 px-3 py-2 align-top"><Inline text={cell} /></td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          case 'list': {
            const items = block.items.map((item, itemIndex) => (
              <li key={itemIndex} className="my-1 pl-1"><Blocks blocks={item} /></li>
            ))
            return block.ordered
              ? <ol key={index} start={block.start} className="my-2 list-decimal space-y-1 pl-6 [&_p]:my-1">{items}</ol>
              : <ul key={index} className="my-2 list-disc space-y-1 pl-6 [&_p]:my-1">{items}</ul>
          }
        }
      })}
    </>
  )
}

function Markdown({ text }: { text: string }) {
  const blocks = useMemo(() => parseMarkdown(text), [text])
  return <Blocks blocks={blocks} />
}

function scrollToSection(id: string) {
  const element = document.getElementById(id)
  if (!element) return
  element.scrollIntoView({ behavior: 'smooth', block: 'start' })
  window.history.replaceState(null, '', `#${id}`)
}

function initialTarget(): string | null {
  const storedSection = sessionStorage.getItem(HELP_SECTION_STORAGE_KEY)
  if (storedSection) return findSectionId(parsedManual, storedSection)
  const hash = window.location.hash.replace(/^#/, '')
  return hash.startsWith('help-') ? hash : null
}

function TableOfContents({ sections, onJump }: { sections: ManualSection[]; onJump: (id: string) => void }) {
  return (
    <ol className="space-y-1 text-sm">
      {sections.map((section) => (
        <li key={section.id}>
          <a
            href={`#${section.id}`}
            onClick={(event) => { event.preventDefault(); onJump(section.id) }}
            className="block rounded-md px-2 py-1 font-semibold text-slate-800 hover:bg-indigo-50 hover:text-indigo-700"
          >
            {section.number}. {section.title}
          </a>
          {section.subsections.length > 0 && (
            <ol className="ml-3 border-l border-slate-200 pl-2">
              {section.subsections.map((subsection) => (
                <li key={subsection.id}>
                  <a
                    href={`#${subsection.id}`}
                    onClick={(event) => { event.preventDefault(); onJump(subsection.id) }}
                    className="block rounded-md px-2 py-0.5 text-slate-600 hover:bg-indigo-50 hover:text-indigo-700"
                  >
                    {subsection.number} {subsection.title}
                  </a>
                </li>
              ))}
            </ol>
          )}
        </li>
      ))}
    </ol>
  )
}

export default function HelpPage({ employeeName, onNavigate, onLoggedOut }: Props) {
  const { logout } = useLogout({ onLoggedOut })
  const [query, setQuery] = useState('')
  const [target] = useState(initialTarget)
  const visibleManual = useMemo(() => filterManualForAudience(parsedManual, getCurrentHelpAudience()), [])
  const sections = useMemo(() => searchManual(visibleManual.sections, query), [visibleManual, query])

  useEffect(() => {
    sessionStorage.removeItem(HELP_SECTION_STORAGE_KEY)
    if (!target) return
    const frame = window.requestAnimationFrame(() => document.getElementById(target)?.scrollIntoView({ block: 'start' }))
    return () => window.cancelAnimationFrame(frame)
  }, [target])

  useEffect(() => () => document.body.classList.remove('help-printing'), [])

  function jump(id: string) {
    if (!document.getElementById(id)) {
      setQuery('')
      window.requestAnimationFrame(() => scrollToSection(id))
      return
    }
    scrollToSection(id)
  }

  function print() {
    document.body.classList.add('help-printing')
    const cleanup = () => {
      document.body.classList.remove('help-printing')
      window.removeEventListener('afterprint', cleanup)
    }
    window.addEventListener('afterprint', cleanup)
    window.print()
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <div className="no-print">
        <TopNav employeeName={employeeName} activeView="help" onNavigate={onNavigate} onSignOut={logout} />
      </div>
      <main className="w-full px-4 py-6 sm:px-6 lg:px-8">
        <header className="no-print mb-5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
              <BookOpen className="h-5 w-5" aria-hidden="true" />
            </span>
            <div>
              <h1 className="text-xl font-bold text-slate-900">Help</h1>
              <p className="text-sm text-slate-500">User manual for the sections available to your account.</p>
            </div>
          </div>
          <button
            type="button"
            onClick={print}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Printer className="h-4 w-4" aria-hidden="true" />
            Print / Save as PDF
          </button>
        </header>
        <div className="grid gap-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
          <aside className="no-print lg:sticky lg:top-4 lg:max-h-[calc(100vh-2rem)] lg:self-start lg:overflow-y-auto">
            <div className="rounded-xl border border-slate-200 bg-white p-3 shadow-sm">
              <label htmlFor="help-search" className="sr-only">Search the manual</label>
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" aria-hidden="true" />
                <input
                  id="help-search"
                  type="search"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="Search help"
                  className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100"
                />
              </div>
              <details className="mt-3 lg:hidden">
                <summary className="cursor-pointer text-sm font-semibold text-slate-700">Contents</summary>
                <nav aria-label="Help contents (mobile)" className="mt-2"><TableOfContents sections={sections} onJump={jump} /></nav>
              </details>
              <nav aria-label="Help contents" className="mt-3 hidden lg:block">
                <TableOfContents sections={sections} onJump={jump} />
              </nav>
            </div>
          </aside>
          <article className="help-document min-w-0 rounded-xl border border-slate-200 bg-white p-5 text-sm text-slate-700 shadow-sm sm:p-8">
            <h1 className="text-2xl font-bold text-slate-900">{visibleManual.title}</h1>
            <Markdown text={visibleManual.intro} />
            {sections.length === 0 ? (
              <p role="status" className="mt-6 rounded-lg bg-slate-50 p-4 text-slate-600">
                No results for &ldquo;{query.trim()}&rdquo;.
              </p>
            ) : sections.map((section) => (
              <section key={section.id} aria-labelledby={section.id} className="mt-8">
                <h2 id={section.id} className="scroll-mt-4 border-b border-slate-200 pb-2 text-xl font-bold text-slate-900">
                  {section.number}. {section.title}
                </h2>
                <Markdown text={section.body} />
                {section.subsections.map((subsection) => (
                  <section key={subsection.id} aria-labelledby={subsection.id} className="mt-6">
                    <h3 id={subsection.id} className="scroll-mt-4 text-base font-bold text-slate-900">
                      {subsection.number} {subsection.title}
                    </h3>
                    <Markdown text={subsection.body} />
                  </section>
                ))}
              </section>
            ))}
          </article>
        </div>
      </main>
    </div>
  )
}

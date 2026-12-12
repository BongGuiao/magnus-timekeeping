import { CircleQuestionMark } from 'lucide-react'
import type { NavView } from '../../components/dashboard/TopNav'
import { getAvailableRoleCodes, getPermissionCodes } from '../../types/role'
import { getHelpAudience, isSectionVisible, type HelpAudience } from './manualAccess'

export const HELP_SECTION_STORAGE_KEY = 'help_section'

export function getCurrentHelpAudience(): HelpAudience {
  return getHelpAudience({ roleCodes: getAvailableRoleCodes(), permissions: getPermissionCodes() })
}

export function openHelp(onNavigate: ((view: NavView) => void) | undefined, section?: string) {
  if (section) sessionStorage.setItem(HELP_SECTION_STORAGE_KEY, section)
  else sessionStorage.removeItem(HELP_SECTION_STORAGE_KEY)
  onNavigate?.('help')
}

interface HelpLinkProps {
  section: string
  onNavigate?: (view: NavView) => void
  className?: string
}

/** Small "?" button that opens the Help manual at a section, rendered only when that section is visible to the user. */
export default function HelpLink({ section, onNavigate, className = '' }: HelpLinkProps) {
  if (!onNavigate || !isSectionVisible(section, getCurrentHelpAudience())) return null
  return (
    <button
      type="button"
      onClick={() => openHelp(onNavigate, section)}
      aria-label={`Help: open manual section ${section}`}
      title={`Help (manual section ${section})`}
      className={`no-print inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-slate-200 bg-white text-slate-500 transition hover:border-indigo-300 hover:text-indigo-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 ${className}`}
    >
      <CircleQuestionMark className="h-4 w-4" aria-hidden="true" />
    </button>
  )
}

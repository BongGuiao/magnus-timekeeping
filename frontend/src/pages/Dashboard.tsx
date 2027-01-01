import { useEffect, useRef, useState } from 'react'
import AttendanceDeadlines from '../components/common/AttendanceDeadlines'
import AbsenceAlerts, { useAbsenceAlerts } from '../components/dashboard/AbsenceAlerts'
import ApprovedDevicesToggle from '../components/dashboard/ApprovedDevicesToggle'
import ReturnToWorkNotices from '../components/dashboard/ReturnToWorkNotices'
import DataTable, { type DataTableColumn } from '../components/common/DataTable'
import AttendanceCorrectionsPanel from '../components/dashboard/AttendanceCorrectionsPanel'
import TeamOverview, { type TeamOverviewItem } from '../components/dashboard/TeamOverview'
import { ChevronDown, ChevronLeft, ChevronRight } from 'lucide-react'
import { mockDashboardData } from '../data/mockDashboard'
import { useLogout } from '../hooks/useLogout'
import {
  approveSupervisorInvalidAttendance,
  decideOvertimeApplication,
  fetchPendingOvertimeApplications,
  fetchTeamDashboardSnapshot,
  fetchSupervisorInvalidAttendance,
  fetchAdminDashboardSnapshot,
  fetchAdminPunchedEmployees,
  fetchRecentAttendanceSnapshot,
  type AdminAttendanceException,
  type AdminDashboardSnapshot,
  type AdminPunchedEmployee,
  type AdminPunchSession,
  type OvertimeApplication,
  type SupervisorInvalidAttendance,
} from '../lib/attendanceApi'
import { fetchPendingDeviceSnapshot, type DeviceRecord, updateDeviceRegistration } from '../lib/deviceApi'
import { fetchAnnouncements, fetchUpcomingHolidays } from '../lib/dashboardContentApi'
import { getManilaDate } from '../lib/employeeRelatedApi'
import { formatPunchTime, punchedEmployeesCsv, punchSessions } from '../lib/punchedEmployeesCsv'
import {
  decideSupervisorPendingLeave,
  fetchLeaveDashboardSnapshot,
  fetchSupervisorPendingLeaveCount,
  fetchSupervisorPendingLeaves,
  formatLeaveBalance,
} from '../lib/leaveApi'
import type { SupervisorPendingLeave } from '../lib/leaveApi'
import TopNav from '../components/dashboard/TopNav'
import type { NavView } from '../components/dashboard/TopNav'
import LeaveBalanceGrid from '../components/dashboard/LeaveBalanceGrid'
import WorkHoursCard from '../components/dashboard/WorkHoursCard'
import RecentAttendanceTable from '../components/dashboard/RecentAttendanceTable'
import OvertimeApprovalsPanel from '../components/dashboard/OvertimeApprovalsPanel'
import OfficialBusinessApprovalsPanel from '../components/dashboard/OfficialBusinessApprovalsPanel'
import IncentiveApprovalsPanel from '../components/dashboard/IncentiveApprovalsPanel'
import SupervisorAttendanceLocationsPanel from '../features/attendance/SupervisorAttendanceLocationsPanel'
import OfflineAttendanceReviewPanel from '../features/attendance/OfflineAttendanceReviewPanel'
import OfflineAttendanceAuditPanel from '../features/attendance/OfflineAttendanceAuditPanel'
import UnresolvedAttendanceApprovals from '../features/attendance/UnresolvedAttendanceApprovals'
import AttendanceExceptionsPanel from '../features/attendance/AttendanceExceptionsPanel'
import HRPunchEditPanel from '../features/attendance/HRPunchEditPanel'
import RegularizationDashboard, { useRegularizationDashboard } from '../features/employees/RegularizationDashboard'
import LeaveApprovalReversal from '../features/employees/LeaveApprovalReversal'
import {
  AnnouncementsCard,
  HolidaysCard,
  LeaveRequestsCard,
} from '../components/dashboard/SideCards'
import {
  getAvailableRoleCodes,
  getSelectedDashboardRole,
  getSelectedDashboardRoleCode,
  hasAnyPermission,
  hasFeature,
  hasPermission,
  normalizeDashboardRole,
  type DashboardRole,
} from '../types/role'
import type {
  Announcement,
  AttendanceLogEntry,
  Holiday,
  LeaveBalance,
  LeaveRequest,
} from '../types/dashboard'

interface Props {
  employeeName: string
  onNavigate?: (view: NavView) => void
  onLoggedOut?: () => void
}

type DeviceReviewStatus = Exclude<DeviceRecord['registration_status'], 'PENDING'>
type AdminDashboardPanel = 'no-login' | 'no-logout' | 'pending-leaves' | 'weekly-hours' | 'invalid-attendance'
type TeamAttendancePanel = 'no-login' | 'no-logout'
type EmployeeDashboardPanel = 'attendance' | 'absences' | 'hours' | 'leave' | 'balances' | 'correction' | 'updates'

function formatWeeklyHours(hours: number): string {
  const totalMinutes = Math.round(hours * 60)
  return `${Math.floor(totalMinutes / 60)}h ${totalMinutes % 60}m`
}

function shiftDate(workDate: string, days: number): string {
  const [year, month, day] = workDate.split('-').map(Number)
  return new Date(Date.UTC(year, month - 1, day + days)).toISOString().slice(0, 10)
}

function formatManilaDate(workDate: string): string {
  return new Date(`${workDate}T00:00:00+08:00`).toLocaleDateString('en-PH', {
    timeZone: 'Asia/Manila',
    weekday: 'long',
    month: 'long',
    day: 'numeric',
    year: 'numeric',
  })
}

export function RecordedAbsencesPanel({ dates, isLoading, error }: {
  dates: string[]
  isLoading: boolean
  error: string | null
}) {
  return (
    <div id="employee-absences" className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <h2 className="text-base font-semibold text-slate-700">Recorded absences this month</h2>
      <p className="mt-1 text-sm text-slate-500">From the first day of this month through today, Philippine time.</p>
      {error ? (
        <p role="alert" className="mt-3 text-sm text-rose-700">{error}</p>
      ) : isLoading ? (
        <p className="mt-3 text-sm text-slate-500">Loading recorded absences…</p>
      ) : dates.length === 0 ? (
        <p className="mt-3 text-sm text-slate-500">No recorded absences this month.</p>
      ) : (
        <ul className="mt-3 space-y-2 text-sm text-slate-700">
          {dates.map((date, index) => <li key={`${date}-${index}`}>{formatManilaDate(date)}</li>)}
        </ul>
      )}
    </div>
  )
}

function SessionLines({ record, line }: { record: AdminPunchedEmployee; line: (session: AdminPunchSession) => string }) {
  const sessions = punchSessions(record)
  if (sessions.length === 1) return <span className="block max-w-56 truncate" title={line(sessions[0])}>{line(sessions[0])}</span>
  return (
    <ul className="space-y-1">
      {sessions.map((session, index) => (
        <li key={index} className="block max-w-56 truncate" title={line(session)}>{line(session)}</li>
      ))}
    </ul>
  )
}

const punchedEmployeeColumns: DataTableColumn<AdminPunchedEmployee>[] = [
  {
    key: 'employee',
    header: 'Employee',
    value: (record) => record.employee_name,
    render: (record) => {
      const count = punchSessions(record).length
      return (
        <div>
          <p className="font-semibold text-slate-900">{record.employee_name}</p>
          <p className="text-xs text-slate-500">{record.employee_code}</p>
          {count > 1 && (
            <p className="mt-1 inline-block rounded bg-amber-100 px-1.5 py-0.5 text-xs font-medium text-amber-800">
              {count} sessions today
            </p>
          )}
        </div>
      )
    },
  },
  {
    key: 'clock-in',
    header: 'Clock in',
    value: (record) => record.clock_in_at ? Date.parse(record.clock_in_at) : -1,
    searchable: false,
    render: (record) => <SessionLines record={record} line={(s) => formatPunchTime(s.clock_in_at)} />,
  },
  {
    key: 'clock-out',
    header: 'Clock out',
    value: (record) => record.clock_out_at ? Date.parse(record.clock_out_at) : -1,
    searchable: false,
    render: (record) => <SessionLines record={record} line={(s) => formatPunchTime(s.clock_out_at)} />,
  },
  {
    key: 'clock-in-location',
    header: 'Clock-in location',
    value: (record) => record.clock_in_location ?? 'Location not captured',
    render: (record) => (
      <SessionLines record={record} line={(s) => s.clock_in_location || 'Location not captured'} />
    ),
  },
]

function getAdminPanelForMetric(label: string): AdminDashboardPanel | null {
  switch (label) {
    case 'No Login':
      return 'no-login'
    case 'No Logout':
      return 'no-logout'
    case 'Pending Leave':
      return 'pending-leaves'
    case 'Hours This Week':
      return 'weekly-hours'
    case 'Invalid Attendance':
      return 'invalid-attendance'
    default:
      return null
  }
}

interface DeviceReviewDraft {
  status: DeviceReviewStatus | ''
  reason: string
}

export default function Dashboard(props: Props) {
  const [roleCode, setRoleCode] = useState(getSelectedDashboardRoleCode)
  useEffect(() => {
    const updateRole = () => setRoleCode(getSelectedDashboardRoleCode())
    window.addEventListener('dashboard-role-change', updateRole)
    return () => window.removeEventListener('dashboard-role-change', updateRole)
  }, [])
  const isAuditor = roleCode.trim().toUpperCase() === 'AUDITOR'
    && getAvailableRoleCodes().some((code) => code.trim().toUpperCase() === 'AUDITOR')
  return isAuditor ? <AuditorDashboard {...props} /> : <OperationalDashboard {...props} />
}

export function AuditorDashboard({ employeeName, onNavigate, onLoggedOut }: Props) {
  const { logout } = useLogout({ onLoggedOut })
  const [isOfflineAuditOpen, setIsOfflineAuditOpen] = useState(false)
  return (
    <div className="min-h-screen bg-slate-100 pb-10">
      <TopNav employeeName={employeeName} activeView="dashboard" onNavigate={onNavigate} onSignOut={logout} />
      <main className="w-full px-4 pt-4 sm:px-6 lg:px-8">
        <TeamOverview role="auditor" employeeName={employeeName} metrics={[]}
          reviews={[
            { id: 'application-audit', label: 'Application Analytics', open: false, onClick: () => onNavigate?.('application-audit') },
            { id: 'attendance-audit', label: 'Attendance Patterns', open: false, onClick: () => onNavigate?.('attendance-audit') },
            { id: 'offline-audit', label: 'Offline attendance audit', open: isOfflineAuditOpen, controls: 'auditor-offline-audit', onClick: () => setIsOfflineAuditOpen((open) => !open) },
          ]}
          reviewNotice={<p className="mb-3 text-xs text-slate-500">Company access is applied by the backend using your current AUDITOR rights. Attendance indicators are review aids, not proof of GPS spoofing.</p>}
        />
        {isOfflineAuditOpen && <div id="auditor-offline-audit"><OfflineAttendanceAuditPanel scope="auditor" /></div>}
      </main>
    </div>
  )
}

function OperationalDashboard({ employeeName, onNavigate, onLoggedOut }: Props) {
  const data = mockDashboardData
  const { logout } = useLogout({ onLoggedOut })
  const [dashboardRole, setDashboardRole] = useState(() => ({
    role: getSelectedDashboardRole(), code: getSelectedDashboardRoleCode(),
  }))
  const { role, code: roleCode } = dashboardRole
  const hasSupervisorRoleCode = getAvailableRoleCodes().some(
    (roleCode) => roleCode.trim().toUpperCase() === 'SUPERVISOR',
  )
  const isAdmin = normalizeDashboardRole(localStorage.getItem('role')) === 'administrator'
  const isHrAdminDashboard = role === 'administrator'
    && roleCode === 'HR_ADMIN' && getAvailableRoleCodes().includes('HR_ADMIN')
  const canReviewTeamLeave = hasPermission('leave.approve_team')
  const canReviewTeamAttendance = hasPermission('attendance.read_team')
  const canReviewTeamOvertime = hasPermission('overtime.approve_team') || isHrAdminDashboard
  const canReviewTeamOfficialBusiness = hasPermission('official_business.approve_team')
  const canReviewIncentives = hasFeature('early_out_incentive')
    && (hasPermission('incentive.approve_team') || isHrAdminDashboard)
  const canReadOrgAttendance = hasPermission('attendance.read_org')
  const canResolveAttendanceExceptions = role === 'administrator'
    && roleCode === 'HR_ADMIN' && canReadOrgAttendance
  const canReviewOfflineAttendance = isHrAdminDashboard || hasPermission('attendance.approve_corrections_team')
  const isSupervisorReturnDashboard = role === 'supervisor'
    && roleCode === 'SUPERVISOR' && getAvailableRoleCodes().includes('SUPERVISOR')
  const regularization = useRegularizationDashboard(isHrAdminDashboard)
  const absenceAlerts = useAbsenceAlerts()
  const [isAbsenceAlertsOpen, setIsAbsenceAlertsOpen] = useState(false)
  const [isReturnToWorkOpen, setIsReturnToWorkOpen] = useState(false)
  const [pendingDevices, setPendingDevices] = useState<DeviceRecord[]>([])
  const [isLoadingDevices, setIsLoadingDevices] = useState(isAdmin)
  const [hasLoadedDevices, setHasLoadedDevices] = useState(false)
  const [snapshotRefreshedAt, setSnapshotRefreshedAt] = useState<string | null>(null)
  const [isPendingListOpen, setIsPendingListOpen] = useState(false)
  const [savingDeviceId, setSavingDeviceId] = useState<string | null>(null)
  const [busyDeviceDecisions, setBusyDeviceDecisions] = useState<Set<string>>(() => new Set())
  const busyDeviceDecisionsRef = useRef(new Set<string>())
  const [deviceReviewDrafts, setDeviceReviewDrafts] = useState<Record<string, DeviceReviewDraft>>({})
  const [deviceError, setDeviceError] = useState<string | null>(null)
  const [adminDashboardSnapshot, setAdminDashboardSnapshot] = useState<AdminDashboardSnapshot | null>(null)
  const [isLoadingAdminDashboard, setIsLoadingAdminDashboard] = useState(isAdmin)
  const [adminDashboardError, setAdminDashboardError] = useState<string | null>(null)
  const [teamDashboardSnapshot, setTeamDashboardSnapshot] = useState<AdminDashboardSnapshot | null>(null)
  const [isLoadingTeamDashboard, setIsLoadingTeamDashboard] = useState(false)
  const [teamDashboardError, setTeamDashboardError] = useState<string | null>(null)
  const [isTeamHoursOpen, setIsTeamHoursOpen] = useState(false)
  const [isTeamLocationsOpen, setIsTeamLocationsOpen] = useState(false)
  const [teamAttendancePanel, setTeamAttendancePanel] = useState<TeamAttendancePanel | null>(null)
  const [adminPanel, setAdminPanel] = useState<AdminDashboardPanel | null>(null)
  const [isOfflineReviewOpen, setIsOfflineReviewOpen] = useState(false)
  const [isOfflineAuditOpen, setIsOfflineAuditOpen] = useState(false)
  const [isAttendanceExceptionsOpen, setIsAttendanceExceptionsOpen] = useState(false)
  const [isPunchEditOpen, setIsPunchEditOpen] = useState(false)
  const [isRegularizationOpen, setIsRegularizationOpen] = useState(false)
  const [isLeaveReversalOpen, setIsLeaveReversalOpen] = useState(false)
  const [isOvertimeReversalOpen, setIsOvertimeReversalOpen] = useState(false)
  const [isPunchedEmployeesOpen, setIsPunchedEmployeesOpen] = useState(false)
  const [punchedEmployeesDate, setPunchedEmployeesDate] = useState(() => getManilaDate())
  const [punchedEmployees, setPunchedEmployees] = useState<AdminPunchedEmployee[]>([])
  const [isLoadingPunchedEmployees, setIsLoadingPunchedEmployees] = useState(false)
  const [punchedEmployeesError, setPunchedEmployeesError] = useState<string | null>(null)
  const [punchedEmployeesCsvError, setPunchedEmployeesCsvError] = useState<string | null>(null)
  const [punchedEmployeesRefreshedAt, setPunchedEmployeesRefreshedAt] = useState<string | null>(null)
  const [recentAttendance, setRecentAttendance] = useState<AttendanceLogEntry[]>([])
  const [weeklyHoursWorked, setWeeklyHoursWorked] = useState<number | null>(null)
  const [missedClockInsThisMonth, setMissedClockInsThisMonth] = useState<number | null>(null)
  const [recordedAbsenceDates, setRecordedAbsenceDates] = useState<string[]>([])
  const [attendanceSnapshotRefreshedAt, setAttendanceSnapshotRefreshedAt] = useState<string | null>(null)
  const [isLoadingRecentAttendance, setIsLoadingRecentAttendance] = useState(false)
  const [recentAttendanceError, setRecentAttendanceError] = useState<string | null>(null)
  const [leaveBalances, setLeaveBalances] = useState<LeaveBalance[]>([])
  const [leaveRequests, setLeaveRequests] = useState<LeaveRequest[]>([])
  const [isLoadingLeaveDashboard, setIsLoadingLeaveDashboard] = useState(false)
  const [leaveDashboardError, setLeaveDashboardError] = useState<string | null>(null)
  const [leaveDashboardRefreshedAt, setLeaveDashboardRefreshedAt] = useState<string | null>(null)
  const [upcomingHolidays, setUpcomingHolidays] = useState<Holiday[]>([])
  const [isLoadingUpcomingHolidays, setIsLoadingUpcomingHolidays] = useState(false)
  const [upcomingHolidaysError, setUpcomingHolidaysError] = useState<string | null>(null)
  const [announcements, setAnnouncements] = useState<Announcement[]>([])
  const [isLoadingAnnouncements, setIsLoadingAnnouncements] = useState(false)
  const [announcementsError, setAnnouncementsError] = useState<string | null>(null)
  const [supervisorPendingLeaves, setSupervisorPendingLeaves] = useState<SupervisorPendingLeave[]>([])
  const [supervisorPendingLeaveCount, setSupervisorPendingLeaveCount] = useState<number | null>(null)
  const [isLoadingSupervisorLeaveCount, setIsLoadingSupervisorLeaveCount] = useState(false)
  const [isLoadingSupervisorLeaves, setIsLoadingSupervisorLeaves] = useState(false)
  const [supervisorLeavesError, setSupervisorLeavesError] = useState<string | null>(null)
  const [isSupervisorLeavePanelOpen, setIsSupervisorLeavePanelOpen] = useState(false)
  const [supervisorLeaveDecisions, setSupervisorLeaveDecisions] = useState<Record<string, 'APPROVED' | 'REJECTED' | ''>>({})
  const [supervisorLeaveReasons, setSupervisorLeaveReasons] = useState<Record<string, string>>({})
  const [savingSupervisorLeaveId, setSavingSupervisorLeaveId] = useState<string | null>(null)
  const [supervisorInvalidAttendance, setSupervisorInvalidAttendance] = useState<SupervisorInvalidAttendance[]>([])
  const [isLoadingInvalidAttendance, setIsLoadingInvalidAttendance] = useState(false)
  const [invalidAttendanceError, setInvalidAttendanceError] = useState<string | null>(null)
  const [isInvalidAttendancePanelOpen, setIsInvalidAttendancePanelOpen] = useState(false)
  const [savingInvalidAttendanceId, setSavingInvalidAttendanceId] = useState<string | null>(null)
  const [pendingOvertimeRequests, setPendingOvertimeRequests] = useState<OvertimeApplication[]>([])
  const [isLoadingOvertimeRequests, setIsLoadingOvertimeRequests] = useState(false)
  const [overtimeRequestsError, setOvertimeRequestsError] = useState<string | null>(null)
  const [isOvertimeApprovalPanelOpen, setIsOvertimeApprovalPanelOpen] = useState(false)
  const [isOfficialBusinessPanelOpen, setIsOfficialBusinessPanelOpen] = useState(false)
  const [pendingOfficialBusinessCount, setPendingOfficialBusinessCount] = useState<number | null>(null)
  const [isIncentivePanelOpen, setIsIncentivePanelOpen] = useState(false)
  const [pendingIncentiveCount, setPendingIncentiveCount] = useState<number | null>(null)
  const [savingOvertimeRequestId, setSavingOvertimeRequestId] = useState<string | null>(null)
  const showEmployeeAttendance = role === 'employee'
  const isTeamDashboard = role === 'supervisor' || role === 'manager'
  const [employeePanel, setEmployeePanel] = useState<EmployeeDashboardPanel | null>(null)
  const isCorrectionFilingOpen = employeePanel === 'correction'
  const [isCorrectionApprovalOpen, setIsCorrectionApprovalOpen] = useState(false)
  const [pendingCorrectionCount, setPendingCorrectionCount] = useState<number | null>(null)
  const teamWeeklyMinutesTotal = teamDashboardSnapshot?.weekly_hours.reduce(
    (total, employee) => total + employee.minutes_worked,
    0,
  )

  useEffect(() => {
    const updateRole = () => {
      setDashboardRole({ role: getSelectedDashboardRole(), code: getSelectedDashboardRoleCode() })
      setIsAttendanceExceptionsOpen(false)
      setIsPunchEditOpen(false)
      setIsRegularizationOpen(false)
      setIsLeaveReversalOpen(false)
      setIsOvertimeReversalOpen(false)
      setIsPunchedEmployeesOpen(false)
      setIsAbsenceAlertsOpen(false)
      setIsReturnToWorkOpen(false)
    }
    window.addEventListener('dashboard-role-change', updateRole)
    return () => window.removeEventListener('dashboard-role-change', updateRole)
  }, [])

  useEffect(() => {
    if (!showEmployeeAttendance) return

    let isCurrent = true
    const refreshRecentAttendance = async (showLoading: boolean) => {
      if (showLoading) setIsLoadingRecentAttendance(true)
      try {
        const snapshot = await fetchRecentAttendanceSnapshot()
        if (!isCurrent) return
        setRecentAttendance(snapshot.entries)
        setWeeklyHoursWorked(snapshot.weeklyHoursWorked)
        setMissedClockInsThisMonth(snapshot.missedClockInsThisMonth)
        setRecordedAbsenceDates(snapshot.recordedAbsenceDates)
        setAttendanceSnapshotRefreshedAt(snapshot.refreshedAt)
        setRecentAttendanceError(null)
      } catch (error) {
        if (!isCurrent) return
        setRecentAttendanceError(
          error instanceof Error ? error.message : 'Could not load recent attendance.',
        )
      } finally {
        if (isCurrent && showLoading) setIsLoadingRecentAttendance(false)
      }
    }

    void refreshRecentAttendance(true)
    const refreshTimer = window.setInterval(() => {
      void refreshRecentAttendance(false)
    }, 5 * 60 * 1000)

    return () => {
      isCurrent = false
      window.clearInterval(refreshTimer)
    }
  }, [showEmployeeAttendance])

  useEffect(() => {
    if (role !== 'employee') return

    let isCurrent = true
    const refreshLeaveDashboard = async (showLoading: boolean) => {
      if (showLoading) setIsLoadingLeaveDashboard(true)
      try {
        const snapshot = await fetchLeaveDashboardSnapshot()
        if (!isCurrent) return
        setLeaveBalances(snapshot.balances.map((balance) => ({
          type: balance.type,
          label: balance.label,
          unitType: balance.unit_type,
          allotted: balance.allotted_minutes,
          used: balance.used_minutes,
          available: balance.available_minutes,
        })))
        setLeaveRequests(snapshot.applications.map((application) => ({
          id: application.id,
          type: application.type,
          startDate: new Date(application.start_at).toLocaleDateString(),
          endDate: new Date(application.end_at).toLocaleDateString(),
          status: application.status,
          rejectionReason: application.rejection_reason,
        })))
        setLeaveDashboardRefreshedAt(snapshot.refreshed_at)
        setLeaveDashboardError(null)
      } catch (error) {
        if (!isCurrent) return
        setLeaveDashboardError(error instanceof Error ? error.message : 'Could not load leave dashboard data.')
      } finally {
        if (isCurrent && showLoading) setIsLoadingLeaveDashboard(false)
      }
    }

    void refreshLeaveDashboard(true)
    const refreshTimer = window.setInterval(() => {
      void refreshLeaveDashboard(false)
    }, 30 * 1000)
    const handleFocus = () => void refreshLeaveDashboard(false)
    window.addEventListener('focus', handleFocus)

    return () => {
      isCurrent = false
      window.clearInterval(refreshTimer)
      window.removeEventListener('focus', handleFocus)
    }
  }, [role])

  useEffect(() => {
    if (role !== 'employee') return

    let isCurrent = true
    const refreshDashboardContent = async (showLoading: boolean) => {
      if (showLoading) {
        setIsLoadingUpcomingHolidays(true)
        setIsLoadingAnnouncements(true)
      }
      try {
        const [holidayResult, announcementResult] = await Promise.allSettled([
          fetchUpcomingHolidays(),
          fetchAnnouncements(),
        ])
        if (!isCurrent) return

        if (holidayResult.status === 'fulfilled') {
          setUpcomingHolidays(holidayResult.value)
          setUpcomingHolidaysError(null)
        } else {
          setUpcomingHolidaysError(
            holidayResult.reason instanceof Error
              ? holidayResult.reason.message
              : 'Could not load upcoming holidays.',
          )
        }

        if (announcementResult.status === 'fulfilled') {
          setAnnouncements(announcementResult.value)
          setAnnouncementsError(null)
        } else {
          setAnnouncementsError(
            announcementResult.reason instanceof Error
              ? announcementResult.reason.message
              : 'Could not load announcements.',
          )
        }
      } finally {
        if (isCurrent && showLoading) {
          setIsLoadingUpcomingHolidays(false)
          setIsLoadingAnnouncements(false)
        }
      }
    }

    void refreshDashboardContent(true)
    const refreshTimer = window.setInterval(() => {
      void refreshDashboardContent(false)
    }, 5 * 60 * 1000)
    const handleFocus = () => void refreshDashboardContent(false)
    window.addEventListener('focus', handleFocus)

    return () => {
      isCurrent = false
      window.clearInterval(refreshTimer)
      window.removeEventListener('focus', handleFocus)
    }
  }, [role])

  useEffect(() => {
    let isCurrent = true
    const refreshPendingLeaveCount = async () => {
      if (!canReviewTeamLeave) return
      setIsLoadingSupervisorLeaveCount(true)
      try {
        const count = await fetchSupervisorPendingLeaveCount()
        if (!isCurrent) return
        setSupervisorPendingLeaveCount(count)
        setSupervisorLeavesError(null)
      } catch (error) {
        if (!isCurrent) return
        setSupervisorLeavesError(
          error instanceof Error ? error.message : 'Could not load pending team leave applications.',
        )
      } finally {
        if (isCurrent) setIsLoadingSupervisorLeaveCount(false)
      }
    }

    const refreshInvalidAttendance = async (showLoading = false) => {
      if (!canReviewTeamAttendance) return
      if (showLoading) setIsLoadingInvalidAttendance(true)
      try {
        const records = await fetchSupervisorInvalidAttendance()
        if (!isCurrent) return
        setSupervisorInvalidAttendance(records)
        setInvalidAttendanceError(null)
      } catch (error) {
        if (!isCurrent) return
        setInvalidAttendanceError(
          error instanceof Error ? error.message : 'Could not load invalid attendance for your team.',
        )
      } finally {
        if (isCurrent && showLoading) setIsLoadingInvalidAttendance(false)
      }
    }

    const refreshOvertimeRequests = async (showLoading = false) => {
      if (!canReviewTeamOvertime) return
      if (showLoading) setIsLoadingOvertimeRequests(true)
      try {
        const requests = await fetchPendingOvertimeApplications()
        if (!isCurrent) return
        setPendingOvertimeRequests(requests)
        setOvertimeRequestsError(null)
      } catch (error) {
        if (!isCurrent) return
        setOvertimeRequestsError(
          error instanceof Error ? error.message : 'Could not load pending overtime applications.',
        )
      } finally {
        if (isCurrent && showLoading) setIsLoadingOvertimeRequests(false)
      }
    }

    if (canReviewTeamLeave) void refreshPendingLeaveCount()
    if (canReviewTeamAttendance) void refreshInvalidAttendance(true)
    if (canReviewTeamOvertime) void refreshOvertimeRequests(true)
    const refreshTimer = window.setInterval(() => {
      if (canReviewTeamLeave) void refreshPendingLeaveCount()
      if (canReviewTeamAttendance) void refreshInvalidAttendance()
      if (canReviewTeamOvertime) void refreshOvertimeRequests()
    }, 30 * 1000)
    const handleFocus = () => {
      if (canReviewTeamLeave) void refreshPendingLeaveCount()
      if (canReviewTeamAttendance) void refreshInvalidAttendance()
      if (canReviewTeamOvertime) void refreshOvertimeRequests()
    }
    window.addEventListener('focus', handleFocus)
    return () => {
      isCurrent = false
      window.clearInterval(refreshTimer)
      window.removeEventListener('focus', handleFocus)
    }
  }, [
    canReviewTeamAttendance,
    canReviewTeamLeave,
    canReviewTeamOvertime,
    isAdmin,
    role,
  ])

  useEffect(() => {
    if (
      (role !== 'supervisor' && role !== 'manager')
      || !canReviewTeamLeave
      || !canReviewTeamAttendance
    ) return

    let isCurrent = true
    const refreshTeamDashboard = async (showLoading: boolean) => {
      if (showLoading) setIsLoadingTeamDashboard(true)
      try {
        const snapshot = await fetchTeamDashboardSnapshot()
        if (!isCurrent) return
        setTeamDashboardSnapshot(snapshot)
        setTeamDashboardError(null)
      } catch (error) {
        if (!isCurrent) return
        setTeamDashboardError(
          error instanceof Error ? error.message : 'Could not load team dashboard details.',
        )
      } finally {
        if (isCurrent && showLoading) setIsLoadingTeamDashboard(false)
      }
    }

    void refreshTeamDashboard(true)
    const refreshTimer = window.setInterval(() => void refreshTeamDashboard(false), 5 * 60 * 1000)
    const handleFocus = () => void refreshTeamDashboard(false)
    window.addEventListener('focus', handleFocus)
    return () => {
      isCurrent = false
      window.clearInterval(refreshTimer)
      window.removeEventListener('focus', handleFocus)
    }
  }, [canReviewTeamAttendance, canReviewTeamLeave, role])

  async function toggleSupervisorLeavePanel() {
    const shouldOpen = !isSupervisorLeavePanelOpen
    setIsSupervisorLeavePanelOpen(shouldOpen)
    if (!shouldOpen) return

    setIsLoadingSupervisorLeaves(true)
    setSupervisorLeavesError(null)
    try {
      const leaves = await fetchSupervisorPendingLeaves()
      setSupervisorPendingLeaves(leaves)
      setSupervisorPendingLeaveCount(leaves.length)
    } catch (error) {
      setSupervisorLeavesError(
        error instanceof Error ? error.message : 'Could not load pending team leave applications.',
      )
    } finally {
      setIsLoadingSupervisorLeaves(false)
    }
  }

  async function toggleInvalidAttendancePanel() {
    const shouldOpen = !isInvalidAttendancePanelOpen
    setIsInvalidAttendancePanelOpen(shouldOpen)
    if (!shouldOpen) return

    setIsLoadingInvalidAttendance(true)
    setInvalidAttendanceError(null)
    try {
      setSupervisorInvalidAttendance(await fetchSupervisorInvalidAttendance())
    } catch (error) {
      setInvalidAttendanceError(
        error instanceof Error ? error.message : 'Could not load invalid attendance for your team.',
      )
    } finally {
      setIsLoadingInvalidAttendance(false)
    }
  }

  async function approveInvalidAttendance(attendanceId: string) {
    setSavingInvalidAttendanceId(attendanceId)
    setInvalidAttendanceError(null)
    try {
      await approveSupervisorInvalidAttendance(attendanceId)
      setSupervisorInvalidAttendance((current) => current.filter((record) => record.id !== attendanceId))
    } catch (error) {
      setInvalidAttendanceError(
        error instanceof Error ? error.message : 'Could not approve this attendance record.',
      )
    } finally {
      setSavingInvalidAttendanceId(null)
    }
  }

  async function decideTeamOvertimeRequest(
    applicationId: string,
    decision: 'APPROVED' | 'REJECTED',
    approvedMinutes: number,
    rejectionReason?: string,
    waiveBreak?: boolean,
    breakWaiverReason?: string,
    expectedBreakMinutes?: number,
  ) {
    setSavingOvertimeRequestId(applicationId)
    setOvertimeRequestsError(null)
    try {
      await decideOvertimeApplication(applicationId, decision, approvedMinutes, rejectionReason, waiveBreak, breakWaiverReason, expectedBreakMinutes)
      setPendingOvertimeRequests((current) => current.filter((request) => request.id !== applicationId))
    } catch (error) {
      setOvertimeRequestsError(
        error instanceof Error ? error.message : 'Could not save the overtime application decision.',
      )
    } finally {
      setSavingOvertimeRequestId(null)
    }
  }

  async function saveSupervisorLeaveDecision(applicationId: string) {
    const decision = supervisorLeaveDecisions[applicationId]
    if (!decision) return
    const rejectionReason = supervisorLeaveReasons[applicationId]?.trim()
    if (decision === 'REJECTED' && !rejectionReason) {
      setSupervisorLeavesError('Enter a rejection reason before saving.')
      return
    }

    setSavingSupervisorLeaveId(applicationId)
    setSupervisorLeavesError(null)
    try {
      await decideSupervisorPendingLeave(applicationId, decision, decision === 'REJECTED' ? rejectionReason : undefined)
      setSupervisorPendingLeaves((current) => current.filter((leave) => leave.id !== applicationId))
      setSupervisorPendingLeaveCount((current) => Math.max(0, (current ?? 0) - 1))
      setSupervisorLeaveDecisions((current) => {
        const { [applicationId]: _savedDecision, ...remaining } = current
        return remaining
      })
    } catch (error) {
      setSupervisorLeavesError(
        error instanceof Error ? error.message : 'Could not save the leave decision.',
      )
    } finally {
      setSavingSupervisorLeaveId(null)
    }
  }

  const dashboardLeaveRequests = role === 'employee' ? leaveRequests : data.leaveRequests
  const dashboardLeaveBalances = role === 'employee' ? leaveBalances : data.leaveBalances

  useEffect(() => {
    if (!isAdmin) return

    let isCurrent = true
    const refreshPendingDevices = async (showLoading: boolean) => {
      if (showLoading) setIsLoadingDevices(true)
      try {
        const snapshot = await fetchPendingDeviceSnapshot()
        if (!isCurrent || busyDeviceDecisionsRef.current.size > 0) return
        setPendingDevices(snapshot.devices)
        setSnapshotRefreshedAt(snapshot.refreshed_at)
        setHasLoadedDevices(true)
        setDeviceError(null)
      } catch (error) {
        if (!isCurrent) return
        setDeviceError(error instanceof Error ? error.message : 'Could not load pending device registrations.')
      } finally {
        if (isCurrent && showLoading) setIsLoadingDevices(false)
      }
    }

    void refreshPendingDevices(true)
    const refreshTimer = window.setInterval(() => {
      void refreshPendingDevices(false)
    }, 5 * 60 * 1000)

    return () => {
      isCurrent = false
      window.clearInterval(refreshTimer)
    }
  }, [isAdmin])

  useEffect(() => {
    if (!isPunchedEmployeesOpen || !canResolveAttendanceExceptions) return

    let isCurrent = true
    void fetchAdminPunchedEmployees(punchedEmployeesDate)
      .then((employees) => {
        if (isCurrent) {
          setPunchedEmployees(employees)
          setPunchedEmployeesRefreshedAt(new Date().toISOString())
        }
      })
      .catch((error: unknown) => {
        if (isCurrent) {
          setPunchedEmployeesError(
            error instanceof Error ? error.message : 'Could not load employees who punched on this date.',
          )
        }
      })
      .finally(() => {
        if (isCurrent) setIsLoadingPunchedEmployees(false)
      })

    return () => {
      isCurrent = false
    }
  }, [canResolveAttendanceExceptions, isPunchedEmployeesOpen, punchedEmployeesDate])

  function openPunchedEmployees() {
    setPunchedEmployeesDate(getManilaDate())
    setIsLoadingPunchedEmployees(true)
    setPunchedEmployeesError(null)
    setPunchedEmployeesCsvError(null)
    setPunchedEmployees([])
    setPunchedEmployeesRefreshedAt(null)
    setIsPunchedEmployeesOpen(true)
  }

  function changePunchedEmployeesDate(workDate: string) {
    setPunchedEmployeesDate(workDate)
    setIsLoadingPunchedEmployees(true)
    setPunchedEmployeesError(null)
    setPunchedEmployeesCsvError(null)
    setPunchedEmployees([])
    setPunchedEmployeesRefreshedAt(null)
  }

  function downloadPunchedEmployees() {
    if (isLoadingPunchedEmployees || punchedEmployeesError || punchedEmployees.length === 0) return
    setPunchedEmployeesCsvError(null)
    try {
      const contents = punchedEmployeesCsv(punchedEmployees)
      const url = URL.createObjectURL(new Blob([contents], { type: 'text/csv;charset=utf-8' }))
      try {
        const link = document.createElement('a')
        link.href = url
        link.download = `employees-punched-${punchedEmployeesDate}.csv`
        document.body.appendChild(link)
        link.click()
        link.remove()
      } finally {
        window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      }
    } catch (error) {
      setPunchedEmployeesCsvError(error instanceof Error ? error.message : 'Could not download punched employees CSV.')
    }
  }

  useEffect(() => {
    if (!isAdmin) return

    let isCurrent = true
    const refreshAdminDashboard = async (showLoading: boolean) => {
      if (showLoading) setIsLoadingAdminDashboard(true)
      try {
        const snapshot = await fetchAdminDashboardSnapshot()
        if (!isCurrent) return
        setAdminDashboardSnapshot(snapshot)
        setAdminDashboardError(null)
      } catch (error) {
        if (!isCurrent) return
        setAdminDashboardError(
          error instanceof Error ? error.message : 'Could not load administrator dashboard details.',
        )
      } finally {
        if (isCurrent && showLoading) setIsLoadingAdminDashboard(false)
      }
    }

    void refreshAdminDashboard(true)
    const refreshTimer = window.setInterval(() => void refreshAdminDashboard(false), 5 * 60 * 1000)
    const handleFocus = () => void refreshAdminDashboard(false)
    window.addEventListener('focus', handleFocus)
    return () => {
      isCurrent = false
      window.clearInterval(refreshTimer)
      window.removeEventListener('focus', handleFocus)
    }
  }, [isAdmin])

  function updateDeviceDraft(deviceId: string, changes: Partial<DeviceReviewDraft>) {
    setDeviceReviewDrafts((current) => {
      const draft = current[deviceId] ?? { status: '', reason: '' }
      return {
        ...current,
        [deviceId]: { ...draft, ...changes },
      }
    })
  }

  function setDeviceDecisionBusy(deviceId: string, busy: boolean) {
    const next = new Set(busyDeviceDecisionsRef.current)
    if (busy) next.add(deviceId)
    else next.delete(deviceId)
    busyDeviceDecisionsRef.current = next
    setBusyDeviceDecisions(next)
  }

  async function saveDeviceReview(deviceId: string) {
    const draft = deviceReviewDrafts[deviceId]
    if (busyDeviceDecisionsRef.current.has(deviceId)
      || !draft?.status || (draft.status === 'REVOKED' && !draft.reason.trim())) return

    setSavingDeviceId(deviceId)
    setDeviceError(null)
    try {
      await updateDeviceRegistration(deviceId, draft.status, draft.reason.trim())
      setPendingDevices((current) => current.filter((device) => device.id !== deviceId))
      setDeviceReviewDrafts((current) => {
        const { [deviceId]: _savedDraft, ...remaining } = current
        return remaining
      })
    } catch (error) {
      setDeviceError(error instanceof Error ? error.message : 'Could not save this device review.')
    } finally {
      setSavingDeviceId(null)
    }
  }

  const adminWeeklyMinutesTotal = adminDashboardSnapshot?.weekly_hours.reduce(
    (total, employee) => total + employee.minutes_worked,
    0,
  )
  const recentNoLogoutCount = recentAttendance.filter((entry) => entry.status === 'no-logout').length
  const roleContent: Record<DashboardRole, {
    title: string
    description: string
    metrics: { label: string; value: string | number; hint: string; icon: string; accent: 'indigo' | 'rose' | 'amber' | 'emerald' }[]
  }> = {
    auditor: { title: 'Auditor dashboard', description: 'Read-only audit reviews.', metrics: [] },
    administrator: {
      title: 'Organization Overview',
      description: 'Organization-wide attendance and leave indicators.',
      metrics: [
        { label: 'No Login', value: isLoadingAdminDashboard ? '…' : adminDashboardSnapshot?.no_login.length ?? '—', hint: 'Click to view this month', icon: '🚪', accent: 'rose' },
        { label: 'No Logout', value: isLoadingAdminDashboard ? '…' : adminDashboardSnapshot?.no_logout.length ?? '—', hint: 'Click to view this month', icon: '⏱️', accent: 'amber' },
        { label: 'Pending Leave', value: isLoadingAdminDashboard ? '…' : adminDashboardSnapshot?.pending_leaves.length ?? '—', hint: 'Click to view pending requests', icon: '📋', accent: 'indigo' },
        {
          label: 'Invalid Attendance',
          value: isLoadingInvalidAttendance ? '…' : invalidAttendanceError ? 'Unavailable' : supervisorInvalidAttendance.length,
          hint: 'Click to review and approve',
          icon: '⚠️',
          accent: 'amber',
        },
        { label: 'Hours This Week', value: isLoadingAdminDashboard ? '…' : adminWeeklyMinutesTotal === undefined ? '—' : formatWeeklyHours(adminWeeklyMinutesTotal / 60), hint: 'Click to view employee hours', icon: '📊', accent: 'emerald' },
      ],
    },
    manager: {
      title: 'Team Overview',
      description: 'Team attendance exceptions, leave approvals, and work hours.',
      metrics: [
        {
          label: 'Recorded Absences',
          value: isLoadingTeamDashboard ? '…' : teamDashboardError ? 'Unavailable' : teamDashboardSnapshot?.no_login.length ?? '—',
          hint: 'Click to review this month',
          icon: '🚪',
          accent: 'rose',
        },
        {
          label: 'Team No Logout',
          value: isLoadingTeamDashboard ? '…' : teamDashboardError ? 'Unavailable' : teamDashboardSnapshot?.no_logout.length ?? '—',
          hint: 'Click to review this month',
          icon: '⏱️',
          accent: 'amber',
        },
        {
          label: 'Leave Requests',
          value: isLoadingSupervisorLeaveCount ? '…' : supervisorLeavesError ? 'Unavailable' : supervisorPendingLeaveCount ?? '—',
          hint: 'Click to review team leave',
          icon: '📋',
          accent: 'indigo',
        },
        {
          label: 'Invalid Attendance',
          value: isLoadingInvalidAttendance ? '…' : invalidAttendanceError ? 'Unavailable' : supervisorInvalidAttendance.length,
          hint: 'Click to review and approve',
          icon: '⚠️',
          accent: 'amber',
        },
        {
          label: 'Team Hours',
          value: isLoadingTeamDashboard
            ? '…'
            : teamDashboardError
              ? 'Unavailable'
              : teamWeeklyMinutesTotal === undefined
                ? '—'
                : formatWeeklyHours(teamWeeklyMinutesTotal / 60),
          hint: 'Team hours recorded',
          icon: '📊',
          accent: 'emerald',
        },
      ],
    },
    supervisor: {
      title: 'Shift Overview',
      description: 'Team attendance exceptions, pending requests, and work hours.',
      metrics: [
        {
          label: 'Recorded Absences',
          value: isLoadingTeamDashboard ? '…' : teamDashboardError ? 'Unavailable' : teamDashboardSnapshot?.no_login.length ?? '—',
          hint: 'Click to review this month',
          icon: '🚪',
          accent: 'rose',
        },
        {
          label: 'Missing Clock-Out',
          value: isLoadingTeamDashboard ? '…' : teamDashboardError ? 'Unavailable' : teamDashboardSnapshot?.no_logout.length ?? '—',
          hint: 'Click to review this month',
          icon: '⏱️',
          accent: 'amber',
        },
        {
          label: 'Pending Requests',
          value: isLoadingSupervisorLeaveCount ? '…' : supervisorLeavesError ? 'Unavailable' : supervisorPendingLeaveCount ?? '—',
          hint: 'Click to review team leave',
          icon: '📋',
          accent: 'indigo',
        },
        {
          label: 'Invalid Attendance',
          value: isLoadingInvalidAttendance ? '…' : invalidAttendanceError ? 'Unavailable' : supervisorInvalidAttendance.length,
          hint: 'Click to review and approve',
          icon: '⚠️',
          accent: 'amber',
        },
        {
          label: 'Hours This Week',
          value: isLoadingTeamDashboard
            ? '…'
            : teamDashboardError
              ? 'Unavailable'
              : teamWeeklyMinutesTotal === undefined
                ? '—'
                : formatWeeklyHours(teamWeeklyMinutesTotal / 60),
          hint: 'Team hours recorded',
          icon: '📊',
          accent: 'emerald',
        },
      ],
    },
    employee: {
      title: 'My Attendance Overview',
      description: 'Your attendance, leave balance, and work-hour summary.',
      metrics: [
        {
          label: 'Recorded Absences',
          value: isLoadingRecentAttendance
            ? 'Loading…'
            : recentAttendanceError
              ? 'Unavailable'
              : missedClockInsThisMonth ?? '—',
          hint: 'Recorded this month',
          icon: '🚪',
          accent: 'rose',
        },
        {
          label: 'No Logout',
          value: isLoadingRecentAttendance || attendanceSnapshotRefreshedAt === null
            ? 'Loading…'
            : recentAttendanceError
              ? 'Unavailable'
              : recentNoLogoutCount,
          hint: 'In recent attendance',
          icon: '⏱️',
          accent: 'amber',
        },
        { label: 'Leave Applications', value: leaveRequests.length, hint: 'Your saved requests', icon: '📋', accent: 'indigo' },
        {
          label: 'Hours This Week',
          value: isLoadingRecentAttendance
            ? 'Loading…'
            : recentAttendanceError
              ? 'Unavailable'
              : weeklyHoursWorked === null
                ? '—'
                : formatWeeklyHours(weeklyHoursWorked),
          hint: `Target ${data.workHours.weeklyTarget}h`,
          icon: '📊',
          accent: 'emerald',
        },
      ],
    },
  }
  const content = roleContent[role]
  const visibleMetrics = content.metrics.filter((metric) => {
    if (role === 'employee') {
      return metric.label === 'Leave Applications'
        ? hasPermission('leave.read_own')
        : hasPermission('attendance.read_own')
    }
    if (role === 'administrator') {
      if (metric.label === 'Pending Leave') return canReviewTeamLeave
      if (metric.label === 'Invalid Attendance') return canReviewTeamAttendance
      return canReadOrgAttendance
    }
    if (metric.label.toLowerCase().includes('leave') || metric.label === 'Pending Requests') {
      return canReviewTeamLeave
    }
    return hasAnyPermission(['attendance.read_team', 'attendance.read_org'])
  })

  function closeTeamReviews() {
    setIsAbsenceAlertsOpen(false)
    setIsReturnToWorkOpen(false)
    setEmployeePanel(null)
    setAdminPanel(null)
    setIsOfflineReviewOpen(false)
    setIsOfflineAuditOpen(false)
    setIsAttendanceExceptionsOpen(false)
    setIsPunchEditOpen(false)
    setIsRegularizationOpen(false)
    setIsLeaveReversalOpen(false)
    setIsOvertimeReversalOpen(false)
    setIsPunchedEmployeesOpen(false)
    setIsTeamHoursOpen(false)
    setIsTeamLocationsOpen(false)
    setTeamAttendancePanel(null)
    setIsSupervisorLeavePanelOpen(false)
    setIsInvalidAttendancePanelOpen(false)
    setIsPendingListOpen(false)
    setIsOvertimeApprovalPanelOpen(false)
    setIsOfficialBusinessPanelOpen(false)
    setIsIncentivePanelOpen(false)
    setIsCorrectionApprovalOpen(false)
  }

  function toggleTeamReview(open: boolean, show: () => void) {
    if (busyDeviceDecisions.size > 0) return
    closeTeamReviews()
    if (!open) show()
  }

  const teamMetrics: TeamOverviewItem[] = canReviewTeamAttendance ? [
    {
      id: 'punched-today',
      label: 'Team punched today',
      value: isLoadingTeamDashboard ? '…' : teamDashboardError ? 'Unavailable'
        : teamDashboardSnapshot?.employees_punched_today ?? '—',
      open: false,
    },
    {
      id: 'missing-in', label: 'Recorded absences',
      value: isLoadingTeamDashboard ? '…' : teamDashboardError ? 'Unavailable' : teamDashboardSnapshot?.no_login.length ?? '—',
      open: teamAttendancePanel === 'no-login',
      onClick: () => toggleTeamReview(teamAttendancePanel === 'no-login', () => setTeamAttendancePanel('no-login')),
    },
    {
      id: 'missing-out', label: 'Missing clock-out',
      value: isLoadingTeamDashboard ? '…' : teamDashboardError ? 'Unavailable' : teamDashboardSnapshot?.no_logout.length ?? '—',
      open: teamAttendancePanel === 'no-logout',
      onClick: () => toggleTeamReview(teamAttendancePanel === 'no-logout', () => setTeamAttendancePanel('no-logout')),
    },
    {
      id: 'hours', label: 'Hours this week',
      value: isLoadingTeamDashboard ? '…' : teamDashboardError ? 'Unavailable'
        : teamWeeklyMinutesTotal === undefined ? '—' : formatWeeklyHours(teamWeeklyMinutesTotal / 60),
      open: isTeamHoursOpen, controls: 'team-hours-this-week',
      onClick: () => toggleTeamReview(isTeamHoursOpen, () => setIsTeamHoursOpen(true)),
    },
  ] : []
  const absenceAlertMetric: TeamOverviewItem = {
    id: 'absence-alerts',
    label: 'Consecutive absence alerts',
    value: absenceAlerts.loading ? '…' : absenceAlerts.error ? 'Unavailable' : absenceAlerts.alerts.length,
    open: isAbsenceAlertsOpen,
    controls: 'absence-alerts-panel',
    onClick: () => toggleTeamReview(isAbsenceAlertsOpen, () => setIsAbsenceAlertsOpen(true)),
  }
  if (isTeamDashboard) teamMetrics.push(absenceAlertMetric)
  const teamReviews: TeamOverviewItem[] = []
  const returnToWorkReview: TeamOverviewItem = {
    id: 'return-to-work-notices', label: 'Return-to-work notices',
    open: isReturnToWorkOpen, controls: 'return-to-work-notices',
    onClick: () => toggleTeamReview(isReturnToWorkOpen, () => setIsReturnToWorkOpen(true)),
  }
  if (isTeamDashboard) teamReviews.push(returnToWorkReview)
  if (isSupervisorReturnDashboard) {
    teamReviews.push({
      id: 'leave-reversal', label: 'Return approved leave for approval',
      open: isLeaveReversalOpen, controls: 'supervisor-leave-reversal',
      onClick: () => toggleTeamReview(isLeaveReversalOpen, () => setIsLeaveReversalOpen(true)),
    }, {
      id: 'overtime-reversal', label: 'Return approved overtime for approval',
      open: isOvertimeReversalOpen, controls: 'supervisor-overtime-reversal',
      onClick: () => toggleTeamReview(isOvertimeReversalOpen, () => setIsOvertimeReversalOpen(true)),
    })
  }
  if (canReviewTeamLeave) teamReviews.push({
    id: 'leave', label: 'Leave',
    value: isLoadingSupervisorLeaveCount ? '…' : supervisorLeavesError ? 'Unavailable' : supervisorPendingLeaveCount ?? '—',
    open: isSupervisorLeavePanelOpen,
    onClick: () => toggleTeamReview(isSupervisorLeavePanelOpen, () => { void toggleSupervisorLeavePanel() }),
  })
  if (canReviewTeamAttendance) teamReviews.push({
    id: 'invalid', label: 'Invalid attendance',
    value: isLoadingInvalidAttendance ? '…' : invalidAttendanceError ? 'Unavailable' : supervisorInvalidAttendance.length,
    open: isInvalidAttendancePanelOpen,
    onClick: () => toggleTeamReview(isInvalidAttendancePanelOpen, () => { void toggleInvalidAttendancePanel() }),
  })
  if (canReviewTeamOvertime) teamReviews.push({
    id: 'overtime', label: 'Overtime',
    value: isLoadingOvertimeRequests ? '…' : overtimeRequestsError ? 'Unavailable' : pendingOvertimeRequests.length,
    open: isOvertimeApprovalPanelOpen,
    onClick: () => toggleTeamReview(isOvertimeApprovalPanelOpen, () => setIsOvertimeApprovalPanelOpen(true)),
  })
  if (canReviewTeamOfficialBusiness) teamReviews.push({
    id: 'ob', label: 'Official business', value: pendingOfficialBusinessCount ?? '—',
    open: isOfficialBusinessPanelOpen,
    onClick: () => toggleTeamReview(isOfficialBusinessPanelOpen, () => setIsOfficialBusinessPanelOpen(true)),
  })
  if (canReviewIncentives) teamReviews.push({
    id: 'incentive', label: 'Early-out incentives', value: pendingIncentiveCount ?? '—',
    open: isIncentivePanelOpen,
    onClick: () => toggleTeamReview(isIncentivePanelOpen, () => setIsIncentivePanelOpen(true)),
  })
  if (hasPermission('attendance.approve_corrections_team')) teamReviews.push({
    id: 'correction', label: 'Attendance corrections', value: pendingCorrectionCount ?? '—',
    open: isCorrectionApprovalOpen, controls: 'supervisor-attendance-corrections',
    onClick: () => toggleTeamReview(isCorrectionApprovalOpen, () => setIsCorrectionApprovalOpen(true)),
  })
  if (canReviewOfflineAttendance) teamReviews.push({
    id: 'offline', label: 'Offline attendance review', open: isOfflineReviewOpen, controls: 'offline-attendance-review',
    onClick: () => toggleTeamReview(isOfflineReviewOpen, () => setIsOfflineReviewOpen(true)),
  })
  if (canReviewOfflineAttendance) teamReviews.push({
    id: 'offline-audit', label: 'Offline attendance audit', open: isOfflineAuditOpen, controls: 'offline-attendance-audit',
    onClick: () => toggleTeamReview(isOfflineAuditOpen, () => setIsOfflineAuditOpen(true)),
  })
  if (role === 'supervisor' && hasSupervisorRoleCode && canReviewTeamAttendance) teamReviews.push({
    id: 'locations', label: 'Team punch locations',
    open: isTeamLocationsOpen, controls: 'team-punch-locations',
    onClick: () => toggleTeamReview(isTeamLocationsOpen, () => setIsTeamLocationsOpen(true)),
  })

  function toggleEmployeePanel(panel: EmployeeDashboardPanel) {
    if (busyDeviceDecisions.size > 0) return
    const shouldOpen = employeePanel !== panel
    closeTeamReviews()
    if (shouldOpen) setEmployeePanel(panel)
  }

  const employeeMetrics: TeamOverviewItem[] = []
  if (hasPermission('attendance.read_own')) {
    employeeMetrics.push(
      {
        id: 'missing-in', label: 'Recorded absences this month',
        value: isLoadingRecentAttendance ? '…' : recentAttendanceError ? 'Unavailable' : missedClockInsThisMonth ?? '—',
        open: employeePanel === 'absences', controls: 'employee-absences',
        onClick: () => toggleEmployeePanel('absences'),
      },
      {
        id: 'missing-out', label: 'Missing clock-outs (recent)',
        value: isLoadingRecentAttendance || attendanceSnapshotRefreshedAt === null ? '…'
          : recentAttendanceError ? 'Unavailable' : recentNoLogoutCount,
        open: employeePanel === 'attendance', controls: 'employee-attendance',
        onClick: () => toggleEmployeePanel('attendance'),
      },
      {
        id: 'hours', label: 'Hours this week',
        value: isLoadingRecentAttendance ? '…' : recentAttendanceError ? 'Unavailable'
          : weeklyHoursWorked === null ? '—' : formatWeeklyHours(weeklyHoursWorked),
        open: employeePanel === 'hours', controls: 'employee-hours',
        onClick: () => toggleEmployeePanel('hours'),
      },
    )
  }
  if (hasPermission('leave.read_own')) employeeMetrics.push({
    id: 'leave', label: 'Leave applications',
    value: isLoadingLeaveDashboard ? '…' : leaveDashboardError ? 'Unavailable' : leaveRequests.length,
    open: employeePanel === 'leave', controls: 'employee-leave',
    onClick: () => toggleEmployeePanel('leave'),
  })
  const employeeActions: TeamOverviewItem[] = []
  if (hasPermission('leave.submit')) employeeActions.push({
    id: 'apply-leave', label: '+ Apply for Leave', open: false,
    onClick: () => onNavigate?.('leave-application'),
  })
  if (hasPermission('attendance.correct_own')) employeeActions.push({
    id: 'correction', label: '+ Apply for Attendance Correction',
    open: isCorrectionFilingOpen, controls: 'employee-attendance-correction',
    onClick: () => toggleEmployeePanel('correction'),
  })
  if (hasPermission('overtime.submit_own')) employeeActions.push({
    id: 'overtime', label: 'Apply for Overtime', open: false,
    onClick: () => onNavigate?.('overtime-application'),
  })
  if (hasPermission('overtime.submit_own')) employeeActions.push({
    id: 'rest-day', label: 'File Rest-Day Work', open: false,
    onClick: () => onNavigate?.('rest-day-application'),
  })
  if (hasPermission('official_business.submit_own')) employeeActions.push({
    id: 'ob', label: 'File Official Business', open: false,
    onClick: () => onNavigate?.('official-business'),
  })
  if (hasPermission('incentive.submit_own')) employeeActions.push({
    id: 'incentive', label: 'Apply for Early-Out Incentive', open: false,
    onClick: () => onNavigate?.('early-out-incentive'),
  })
  if (hasPermission('payroll.read_own')) employeeActions.push({
    id: 'payroll', label: 'Payroll Review', open: false,
    onClick: () => onNavigate?.('payroll-review'),
  })
  if (hasPermission('leave.read_own')) employeeActions.push(
    {
      id: 'balances', label: 'Leave balances', open: employeePanel === 'balances', controls: 'employee-balances',
      onClick: () => toggleEmployeePanel('balances'),
    },
    {
      id: 'leave', label: 'My leave requests', open: employeePanel === 'leave', controls: 'employee-leave',
      value: isLoadingLeaveDashboard ? '…' : leaveDashboardError ? 'Unavailable' : leaveRequests.length,
      onClick: () => toggleEmployeePanel('leave'),
    },
  )
  if (hasPermission('attendance.read_own')) employeeActions.push({
    id: 'attendance', label: 'Recent attendance', open: employeePanel === 'attendance', controls: 'employee-attendance',
    onClick: () => toggleEmployeePanel('attendance'),
  })
  employeeActions.push({
    id: 'updates', label: 'Holidays & announcements', open: employeePanel === 'updates', controls: 'employee-updates',
    onClick: () => toggleEmployeePanel('updates'),
  })
  const adminMetrics: TeamOverviewItem[] = visibleMetrics
    .filter((metric) => !['Pending Leave', 'Invalid Attendance'].includes(metric.label))
    .map((metric) => {
      const panel = getAdminPanelForMetric(metric.label)
      return {
        id: panel === 'no-login' ? 'missing-in' : panel === 'no-logout' ? 'missing-out' : 'hours',
        label: panel === 'no-login' ? 'Recorded absences' : panel === 'no-logout' ? 'Missing clock-out' : 'Hours this week',
        value: adminDashboardError ? 'Unavailable' : metric.value,
        open: adminPanel === panel,
        onClick: () => { if (panel) toggleTeamReview(adminPanel === panel, () => setAdminPanel(panel)) },
      }
    })
  adminMetrics.push(absenceAlertMetric)
  if (isHrAdminDashboard && canReadOrgAttendance) adminMetrics.push({
    id: 'edit-punches', label: 'Edit clock-in / clock-out',
    open: isPunchEditOpen, controls: 'hr-punch-edit',
    onClick: () => toggleTeamReview(isPunchEditOpen, () => setIsPunchEditOpen(true)),
  })
  const adminReviews: TeamOverviewItem[] = []
  if (isHrAdminDashboard) adminReviews.push(returnToWorkReview)
  if (canReviewTeamLeave && canReadOrgAttendance) adminReviews.push({
    id: 'leave', label: 'All pending leave',
    value: isLoadingAdminDashboard ? '…' : adminDashboardError ? 'Unavailable' : adminDashboardSnapshot?.pending_leaves.length ?? '—',
    open: adminPanel === 'pending-leaves',
    onClick: () => toggleTeamReview(adminPanel === 'pending-leaves', () => setAdminPanel('pending-leaves')),
  })
  if (canReviewTeamAttendance) adminReviews.push({
    id: 'invalid', label: 'Invalid attendance',
    value: isLoadingInvalidAttendance ? '…' : invalidAttendanceError ? 'Unavailable' : supervisorInvalidAttendance.length,
    open: adminPanel === 'invalid-attendance',
    onClick: () => toggleTeamReview(adminPanel === 'invalid-attendance', () => setAdminPanel('invalid-attendance')),
  })
  const adminReviewItems: TeamOverviewItem[] = teamReviews
    .filter((item) => ['overtime', 'ob', 'incentive', 'leave', 'correction'].includes(item.id))
    .map((item) => item.id === 'leave'
      ? { ...item, id: 'assigned-leave', label: 'Assigned leave approvals' }
      : item)
  if (isAdmin) {
    adminReviewItems.push({
      id: 'devices', label: 'Devices',
      value: isLoadingDevices ? '…' : deviceError ? 'Unavailable' : hasLoadedDevices ? pendingDevices.length : '—',
      open: isPendingListOpen,
      onClick: () => toggleTeamReview(isPendingListOpen, () => setIsPendingListOpen(true)),
    })
  }
  adminReviewItems.push(...teamReviews.filter((item) => item.id === 'offline' || item.id === 'offline-audit'))
  if (isAdmin) {
    if (canResolveAttendanceExceptions) {
      const deviceIndex = adminReviewItems.findIndex((item) => item.id === 'devices')
      adminReviewItems.splice(deviceIndex < 0 ? adminReviewItems.length : deviceIndex, 0, {
        id: 'punched-today',
        label: 'Employees punched today',
        value: isLoadingAdminDashboard ? '…' : adminDashboardError ? 'Unavailable'
          : adminDashboardSnapshot?.employees_punched_today ?? '—',
        open: isPunchedEmployeesOpen,
        controls: 'admin-punched-employees',
        onClick: () => toggleTeamReview(
          isPunchedEmployeesOpen,
          openPunchedEmployees,
        ),
      })
    }
  }
  adminReviews.push(...adminReviewItems)
  if (canResolveAttendanceExceptions) adminReviews.push({
    id: 'attendance-exceptions', label: 'Resolve Attendance Exceptions',
    open: isAttendanceExceptionsOpen, controls: 'hr-attendance-exceptions',
    onClick: () => toggleTeamReview(isAttendanceExceptionsOpen, () => setIsAttendanceExceptionsOpen(true)),
  })
  if (isHrAdminDashboard) {
    if (regularization.review?.candidates.length || regularization.error || isRegularizationOpen) {
      adminReviews.push({
        id: 'regularization', label: 'Regularization candidates',
        value: regularization.error ? 'Unavailable' : regularization.review?.candidates.length,
        open: isRegularizationOpen, controls: 'regularization-candidate-list',
        onClick: () => toggleTeamReview(isRegularizationOpen, () => setIsRegularizationOpen(true)),
      })
    }
    adminReviews.push({
      id: 'leave-reversal', label: 'Return approved leave for approval',
      open: isLeaveReversalOpen, controls: 'hr-leave-reversal',
      onClick: () => toggleTeamReview(isLeaveReversalOpen, () => setIsLeaveReversalOpen(true)),
    })
    adminReviews.push({
      id: 'overtime-reversal', label: 'Return approved overtime for approval',
      open: isOvertimeReversalOpen, controls: 'hr-overtime-reversal',
      onClick: () => toggleTeamReview(isOvertimeReversalOpen, () => setIsOvertimeReversalOpen(true)),
    })
  }

  return (
    <div className="min-h-screen bg-slate-100 pb-10">
      <TopNav employeeName={employeeName} activeView="dashboard" onNavigate={onNavigate} onSignOut={logout} />

      <main className="w-full px-4 pt-4 sm:px-6 lg:px-8">
        {isHrAdminDashboard && (
          <button type="button" onClick={() => onNavigate?.('hr-analytics')}
            className="mb-4 flex w-full flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-200 bg-indigo-50 px-5 py-3 text-left hover:bg-indigo-100">
            <span className="text-sm font-semibold text-indigo-900">HR Analytics</span>
            <span className="text-xs text-indigo-700">Headcount, attendance, overtime, payroll readiness and data quality</span>
          </button>
        )}
        <UnresolvedAttendanceApprovals onNavigate={onNavigate} />
        {isTeamDashboard ? (
          <TeamOverview role={role} employeeName={employeeName} metrics={teamMetrics} reviews={teamReviews} />
        ) : role === 'employee' ? (
          <TeamOverview role="employee" employeeName={employeeName} metrics={employeeMetrics} reviews={employeeActions} />
        ) : (
          <TeamOverview role="administrator" employeeName={employeeName} metrics={adminMetrics} reviews={adminReviews} />
        )}

        {isAbsenceAlertsOpen && (
          <AbsenceAlerts state={absenceAlerts} onClose={() => setIsAbsenceAlertsOpen(false)} />
        )}
        {isReturnToWorkOpen && (isTeamDashboard || isHrAdminDashboard) && (
          <ReturnToWorkNotices canConfirm={isHrAdminDashboard} onClose={() => setIsReturnToWorkOpen(false)} />
        )}
        {isHrAdminDashboard && canReadOrgAttendance && isPunchEditOpen && <HRPunchEditPanel onClose={() => setIsPunchEditOpen(false)} />}
        {isHrAdminDashboard && isRegularizationOpen && <RegularizationDashboard state={regularization} />}
        {(isHrAdminDashboard || isSupervisorReturnDashboard) && isLeaveReversalOpen &&
          <LeaveApprovalReversal dashboardRoleCode={isHrAdminDashboard ? 'HR_ADMIN' : 'SUPERVISOR'} />}
        {(isHrAdminDashboard || isSupervisorReturnDashboard) && isOvertimeReversalOpen &&
          <LeaveApprovalReversal mode="overtime" dashboardRoleCode={isHrAdminDashboard ? 'HR_ADMIN' : 'SUPERVISOR'} />}

        {canResolveAttendanceExceptions && (
          <section
            id="admin-punched-employees"
            hidden={!isPunchedEmployeesOpen}
            className="mt-6 rounded-2xl border border-sky-200 bg-white p-6 shadow-sm"
          >
            <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
              <div>
                <h2 className="text-lg font-extrabold text-slate-900">
                  {punchedEmployeesDate === getManilaDate()
                    ? 'Employees punched today'
                    : `Employees punched on ${formatManilaDate(punchedEmployeesDate)}`}
                </h2>
                <p className="mt-1 text-sm text-slate-500">
                  Active employees with a valid raw clock-in or clock-out on {formatManilaDate(punchedEmployeesDate)}.
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  CSV includes all employees for this date, regardless of search or page. Store it securely.
                </p>
                {punchedEmployeesRefreshedAt && (
                  <p className="mt-1 text-xs text-slate-400">
                    Records loaded {new Date(punchedEmployeesRefreshedAt).toLocaleString()}
                  </p>
                )}
              </div>
              {punchedEmployeesError && (
                <p
                  role="alert"
                  className="w-full rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-sm text-rose-700 sm:mx-4 sm:w-auto sm:flex-1 sm:text-center"
                >
                  {punchedEmployeesError}
                </p>
              )}
              {punchedEmployeesCsvError && (
                <p role="alert" className="text-sm text-rose-700">{punchedEmployeesCsvError}</p>
              )}
              <button
                type="button"
                onClick={() => setIsPunchedEmployeesOpen(false)}
                className="w-fit rounded-lg border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-600 hover:bg-slate-50"
              >
                Close
              </button>
            </div>
            <div className="mt-5">
              <DataTable
                rows={punchedEmployees}
                columns={punchedEmployeeColumns}
                getRowKey={(record) => record.employee_id}
                searchPlaceholder="Search employee name, number, or location"
                emptyMessage={
                  isLoadingPunchedEmployees
                    ? 'Loading employees who punched on this date…'
                    : punchedEmployeesError
                      ? 'Punch records could not be loaded.'
                      : 'No employees have punched in or out on this date.'
                }
                pageSize={10}
                toolbar={
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={downloadPunchedEmployees}
                      disabled={isLoadingPunchedEmployees || Boolean(punchedEmployeesError) || punchedEmployees.length === 0}
                      className="inline-flex h-9 items-center whitespace-nowrap rounded-md border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      Download CSV
                    </button>
                    <button
                      type="button"
                      onClick={() => changePunchedEmployeesDate(shiftDate(punchedEmployeesDate, -1))}
                      aria-label="Previous day"
                      title="Previous day"
                      className="inline-flex h-9 items-center gap-1 rounded-md border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      <ChevronLeft className="h-4 w-4" aria-hidden="true" />
                      Previous
                    </button>
                    <button
                      type="button"
                      onClick={() => changePunchedEmployeesDate(shiftDate(punchedEmployeesDate, 1))}
                      disabled={punchedEmployeesDate >= getManilaDate()}
                      aria-label="Next day"
                      title="Next day"
                      className="inline-flex h-9 items-center gap-1 rounded-md border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      Next
                      <ChevronRight className="h-4 w-4" aria-hidden="true" />
                    </button>
                  </div>
                }
              />
            </div>
          </section>
        )}

        {canReviewOfflineAttendance && (
          <div id="offline-attendance-review" hidden={!isOfflineReviewOpen}><OfflineAttendanceReviewPanel /></div>
        )}
        {canReviewOfflineAttendance && isOfflineAuditOpen && (
          <div id="offline-attendance-audit"><OfflineAttendanceAuditPanel scope={isHrAdminDashboard ? 'hr' : 'team'} /></div>
        )}
        {canResolveAttendanceExceptions && (
          <div id="hr-attendance-exceptions" hidden={!isAttendanceExceptionsOpen}>
            {isAttendanceExceptionsOpen && <AttendanceExceptionsPanel />}
          </div>
        )}
        {hasPermission('attendance.approve_corrections_team') && (
          <div id="supervisor-attendance-corrections" hidden={!isCorrectionApprovalOpen}>
            <AttendanceCorrectionsPanel scope="team" onPendingCountChange={setPendingCorrectionCount} />
          </div>
        )}

        {canReviewTeamOvertime && isOvertimeApprovalPanelOpen && (
          <OvertimeApprovalsPanel
            requests={pendingOvertimeRequests}
            isLoading={isLoadingOvertimeRequests}
            error={overtimeRequestsError}
            savingId={savingOvertimeRequestId}
            onDecision={decideTeamOvertimeRequest}
          />
        )}

        {canReviewTeamOfficialBusiness && (isTeamDashboard || isOfficialBusinessPanelOpen) && (
          <div hidden={isTeamDashboard && !isOfficialBusinessPanelOpen}>
            <OfficialBusinessApprovalsPanel onPendingCountChange={setPendingOfficialBusinessCount} />
          </div>
        )}

        {canReviewIncentives && (isTeamDashboard || isHrAdminDashboard || isIncentivePanelOpen) && (
          <div hidden={!isIncentivePanelOpen}>
            <IncentiveApprovalsPanel onPendingCountChange={setPendingIncentiveCount} />
          </div>
        )}

        {(role === 'supervisor' || role === 'manager') && teamAttendancePanel !== null && (
          <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="text-lg font-extrabold text-slate-900">
                  {teamAttendancePanel === 'no-login' ? 'Recorded team absences' : 'Team members with no clock-out'}
                </h2>
                <p className="mt-1 text-sm text-slate-500">
                  {teamAttendancePanel === 'no-login'
                    ? 'Attendance records marked absent this month, excluding leave days and shifts whose expected clock-in time has not been reached. Days without an attendance record are not included.'
                    : 'Clocked-in attendance records this month with no clock-out, shown 22 hours after clock-in.'}
                </p>
                {teamDashboardSnapshot && (
                  <p className="mt-1 text-xs text-slate-400">
                    Snapshot refreshed {new Date(teamDashboardSnapshot.refreshed_at).toLocaleString()}
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={() => setTeamAttendancePanel(null)}
                className="w-fit rounded-lg border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-600 hover:bg-slate-50"
              >
                Close
              </button>
            </div>
            {teamDashboardError && (
              <p role="alert" className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
                {teamDashboardError}
              </p>
            )}
            {isLoadingTeamDashboard && !teamDashboardSnapshot ? (
              <p className="mt-5 text-sm text-slate-500">Loading team attendance…</p>
            ) : teamDashboardError && !teamDashboardSnapshot ? null : (
              (() => {
                const records = teamAttendancePanel === 'no-login'
                  ? teamDashboardSnapshot?.no_login ?? []
                  : teamDashboardSnapshot?.no_logout ?? []
                return records.length === 0 ? (
                  <p className="mt-5 rounded-lg bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">
                    No matching attendance records.
                  </p>
                ) : (
                  <div className="mt-5 overflow-x-auto">
                    <table className="w-full min-w-[680px] text-left text-sm">
                      <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400">
                        <tr>
                          <th className="px-3 py-3">Employee</th>
                          <th className="px-3 py-3">Date</th>
                          <th className="px-3 py-3">Clock in</th>
                          <th className="px-3 py-3">Clock out</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {records.map((record) => (
                          <tr key={`${record.employee_id}-${record.work_date}`}>
                            <td className="px-3 py-3">
                              <p className="font-semibold text-slate-900">{record.employee_name}</p>
                              <p className="text-xs text-slate-500">{record.employee_code}</p>
                            </td>
                            <td className="px-3 py-3 text-slate-600">
                              {new Date(`${record.work_date}T00:00:00+08:00`).toLocaleDateString('en-PH', { timeZone: 'Asia/Manila' })}
                            </td>
                            <td className="px-3 py-3 text-slate-600">
                              {record.time_in ? new Date(record.time_in).toLocaleTimeString('en-PH', { timeZone: 'Asia/Manila', hour: '2-digit', minute: '2-digit' }) : '—'}
                            </td>
                            <td className="px-3 py-3 text-slate-600">
                              {record.time_out ? new Date(record.time_out).toLocaleTimeString('en-PH', { timeZone: 'Asia/Manila', hour: '2-digit', minute: '2-digit' }) : '—'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )
              })()
            )}
          </section>
        )}

        {isAdmin && role === 'administrator' && adminPanel !== null && (
          <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
              <div>
                <h2 className="text-lg font-extrabold text-slate-900">
                  {adminPanel === 'no-login'
                    ? 'Recorded team absences'
                    : adminPanel === 'no-logout'
                      ? 'Team members with no clock-out'
                      : adminPanel === 'pending-leaves'
                        ? 'Pending leave requests'
                        : adminPanel === 'invalid-attendance' ? 'Invalid attendance' : 'Employee hours this week'}
                </h2>
                <p className="mt-1 text-sm text-slate-500">
                  {adminPanel === 'invalid-attendance'
                    ? 'Invalid attendance assigned to you for review.'
                    : adminPanel === 'no-login'
                      ? 'Attendance records marked absent this month, excluding leave days and shifts whose expected clock-in time has not been reached. Days without an attendance record are not included.'
                    : adminPanel === 'no-logout'
                      ? 'Clocked-in attendance records this month with no clock-out, shown 22 hours after clock-in.'
                    : adminPanel === 'pending-leaves'
                      ? 'Organization-wide overview. Use Assigned leave approvals to review requests assigned to you.'
                      : 'Recorded hours from Monday through today.'}
                </p>
                {adminDashboardSnapshot && (
                  <p className="mt-1 text-xs text-slate-400">
                    Snapshot refreshed {new Date(adminDashboardSnapshot.refreshed_at).toLocaleString()}
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={() => setAdminPanel(null)}
                className="w-fit rounded-lg border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-600 hover:bg-slate-50"
              >
                Close
              </button>
            </div>

            {adminPanel !== 'invalid-attendance' && adminDashboardError && (
              <p role="alert" className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
                {adminDashboardError}
              </p>
            )}
            {adminPanel === 'invalid-attendance' && invalidAttendanceError && (
              <p role="alert" className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
                {invalidAttendanceError}
              </p>
            )}
            {adminPanel !== 'invalid-attendance' && isLoadingAdminDashboard && !adminDashboardSnapshot ? (
              <p className="mt-5 text-sm text-slate-500">Loading administrator dashboard details…</p>
            ) : adminPanel !== 'invalid-attendance' && adminDashboardError && !adminDashboardSnapshot ? null : (
              <div className="mt-5 overflow-x-auto">
                {adminPanel === 'no-login' || adminPanel === 'no-logout' ? (
                  (() => {
                    const records: AdminAttendanceException[] = adminPanel === 'no-login'
                      ? adminDashboardSnapshot?.no_login ?? []
                      : adminDashboardSnapshot?.no_logout ?? []
                    return records.length === 0 ? (
                      <p className="rounded-lg bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">
                        No matching attendance records.
                      </p>
                    ) : (
                      <table className="w-full min-w-[680px] text-left text-sm">
                        <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400">
                          <tr>
                            <th className="px-3 py-3">Employee</th>
                            <th className="px-3 py-3">Supervisor</th>
                            <th className="px-3 py-3">Date</th>
                            <th className="px-3 py-3">Time in</th>
                            <th className="px-3 py-3">Time out</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {records.map((record) => (
                            <tr key={`${record.employee_id}-${record.work_date}`}>
                              <td className="px-3 py-3">
                                <p className="font-semibold text-slate-900">{record.employee_name}</p>
                                <p className="text-xs text-slate-500">{record.employee_code}</p>
                              </td>
                              <td className="px-3 py-3">
                                <p className="font-semibold text-slate-900">{record.supervisor_name}</p>
                                <p className="text-xs text-slate-500">{record.supervisor_code}</p>
                              </td>
                              <td className="px-3 py-3 text-slate-600">
                                {new Date(`${record.work_date}T00:00:00+08:00`).toLocaleDateString('en-PH', { timeZone: 'Asia/Manila' })}
                              </td>
                              <td className="px-3 py-3 text-slate-600">
                                {record.time_in ? new Date(record.time_in).toLocaleTimeString('en-PH', { timeZone: 'Asia/Manila', hour: '2-digit', minute: '2-digit' }) : '—'}
                              </td>
                              <td className="px-3 py-3 text-slate-600">
                                {record.time_out ? new Date(record.time_out).toLocaleTimeString('en-PH', { timeZone: 'Asia/Manila', hour: '2-digit', minute: '2-digit' }) : '—'}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )
                  })()
                ) : adminPanel === 'invalid-attendance' ? (
                  isLoadingInvalidAttendance ? (
                    <p className="rounded-lg bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">
                      Loading invalid attendance…
                    </p>
                  ) : invalidAttendanceError && supervisorInvalidAttendance.length === 0 ? null
                  : supervisorInvalidAttendance.length ? (
                    <table className="w-full min-w-[760px] text-left text-sm">
                      <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400">
                        <tr>
                          <th className="px-3 py-3">Employee</th>
                          <th className="px-3 py-3">Work date</th>
                          <th className="px-3 py-3">Clock in</th>
                          <th className="px-3 py-3">Clock out</th>
                          <th className="px-3 py-3 text-right">Action</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {supervisorInvalidAttendance.map((record) => {
                          const isSaving = savingInvalidAttendanceId === record.id
                          return (
                            <tr key={record.id}>
                              <td className="px-3 py-3">
                                <p className="font-semibold text-slate-900">{record.employee_name}</p>
                                <p className="text-xs text-slate-500">{record.employee_code}</p>
                              </td>
                              <td className="px-3 py-3 text-slate-600">
                                {new Date(`${record.work_date}T00:00:00+08:00`).toLocaleDateString('en-PH', { timeZone: 'Asia/Manila' })}
                              </td>
                              <td className="px-3 py-3 text-slate-600">
                                {record.time_in ? new Date(record.time_in).toLocaleTimeString('en-PH', { timeZone: 'Asia/Manila', hour: '2-digit', minute: '2-digit' }) : '—'}
                              </td>
                              <td className="px-3 py-3 text-slate-600">
                                {record.time_out ? new Date(record.time_out).toLocaleTimeString('en-PH', { timeZone: 'Asia/Manila', hour: '2-digit', minute: '2-digit' }) : '—'}
                              </td>
                              <td className="px-3 py-3 text-right">
                                <button
                                  type="button"
                                  disabled={savingInvalidAttendanceId !== null}
                                  onClick={() => void approveInvalidAttendance(record.id)}
                                  className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-emerald-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
                                >
                                  {isSaving ? 'Approving…' : 'Approve'}
                                </button>
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  ) : (
                    <p className="rounded-lg bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">
                      There are no invalid attendance records awaiting review.
                    </p>
                  )
                ) : adminPanel === 'pending-leaves' ? (
                  adminDashboardSnapshot?.pending_leaves.length ? (
                    <table className="w-full min-w-[800px] text-left text-sm">
                      <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400">
                        <tr>
                          <th className="px-3 py-3">Employee</th>
                          <th className="px-3 py-3">Application</th>
                          <th className="px-3 py-3">Leave</th>
                          <th className="px-3 py-3">Dates</th>
                          <th className="px-3 py-3">Requested</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {adminDashboardSnapshot.pending_leaves.map((leave) => (
                          <tr key={leave.id}>
                            <td className="px-3 py-3">
                              <p className="font-semibold text-slate-900">{leave.employee_name}</p>
                              <p className="text-xs text-slate-500">{leave.employee_code}</p>
                            </td>
                            <td className="px-3 py-3 text-slate-600">{leave.application_no}</td>
                            <td className="px-3 py-3 text-slate-600">{leave.leave_type}</td>
                            <td className="px-3 py-3 text-slate-600">
                              {new Date(leave.start_at).toLocaleDateString()} – {new Date(leave.end_at).toLocaleDateString()}
                            </td>
                            <td className="px-3 py-3 text-slate-600">{formatWeeklyHours(leave.requested_minutes / 60)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  ) : (
                    <p className="rounded-lg bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">
                      There are no pending leave requests.
                    </p>
                  )
                ) : adminDashboardSnapshot?.weekly_hours.length ? (
                  <table className="w-full min-w-[600px] text-left text-sm">
                    <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400">
                      <tr>
                        <th className="px-3 py-3">Employee</th>
                        <th className="px-3 py-3">Hours this week</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {adminDashboardSnapshot.weekly_hours.map((employee) => (
                        <tr key={employee.employee_id}>
                          <td className="px-3 py-3">
                            <p className="font-semibold text-slate-900">{employee.employee_name}</p>
                            <p className="text-xs text-slate-500">{employee.employee_code}</p>
                          </td>
                          <td className="px-3 py-3 font-semibold text-slate-700">
                            {formatWeeklyHours(employee.minutes_worked / 60)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : (
                  <p className="rounded-lg bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">
                    No completed attendance hours have been recorded this week.
                  </p>
                )}
              </div>
            )}
          </section>
        )}

        {canReviewTeamLeave && isSupervisorLeavePanelOpen && (
          <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <AttendanceDeadlines scope="team" />
            <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
              <div>
                <h2 className="text-lg font-extrabold text-slate-900">Pending leave approvals</h2>
                <p className="mt-1 text-sm text-slate-500">
                  Review leave applications assigned to you.
                </p>
              </div>
              <span className="w-fit rounded-full bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-700">
                {isLoadingSupervisorLeaveCount ? '…' : supervisorLeavesError ? 'Unavailable' : `${supervisorPendingLeaveCount ?? '—'} pending`}
              </span>
            </div>

            {supervisorLeavesError && (
              <p role="alert" className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
                {supervisorLeavesError}
              </p>
            )}
            {isLoadingSupervisorLeaves ? (
              <p className="mt-5 text-sm text-slate-500">Loading pending leave applications…</p>
            ) : supervisorLeavesError && supervisorPendingLeaves.length === 0 ? null
            : supervisorPendingLeaves.length === 0 ? (
              <p className="mt-5 rounded-lg bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">
                There are no pending leave applications assigned to you.
              </p>
            ) : (
              <div className="mt-5 overflow-x-auto">
                <table className="w-full min-w-[960px] text-left text-sm">
                  <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400">
                    <tr>
                      <th className="px-3 py-3">Employee</th>
                      <th className="px-3 py-3">Leave</th>
                      <th className="px-3 py-3">Dates</th>
                      <th className="px-3 py-3">Reason</th>
                      <th className="px-3 py-3">Decision</th>
                      <th className="px-3 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {supervisorPendingLeaves.map((leave) => {
                      const decision = supervisorLeaveDecisions[leave.id] ?? ''
                      const isSaving = savingSupervisorLeaveId === leave.id
                      return (
                        <tr key={leave.id} className="align-top">
                          <td className="px-3 py-4">
                            <p className="font-semibold text-slate-900">{leave.employee_name}</p>
                            <p className="mt-1 text-xs text-slate-500">{leave.employee_no} · {leave.application_no}</p>
                          </td>
                          <td className="px-3 py-4">
                            <p className="font-semibold text-slate-800">{leave.leave_type_name}</p>
                            <p className="mt-1 text-xs text-slate-500">{formatLeaveBalance(leave.requested_minutes, leave.unit_type)}</p>
                          </td>
                          <td className="px-3 py-4 text-slate-600">
                            {new Date(leave.start_at).toLocaleString()} – {new Date(leave.end_at).toLocaleString()}
                          </td>
                          <td className="max-w-xs whitespace-normal px-3 py-4 text-slate-600">{leave.reason}</td>
                          <td className="px-3 py-4">
                            <label className="sr-only" htmlFor={`leave-decision-${leave.id}`}>Decision for {leave.employee_name}</label>
                            <select
                              id={`leave-decision-${leave.id}`}
                              value={decision}
                              disabled={isSaving}
                              onChange={(event) => setSupervisorLeaveDecisions((current) => ({
                                ...current,
                                [leave.id]: event.target.value as 'APPROVED' | 'REJECTED' | '',
                              }))}
                              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100 disabled:opacity-50"
                            >
                              <option value="">Select decision</option>
                              <option value="APPROVED">Approve</option>
                              <option value="REJECTED">Reject</option>
                            </select>
                            {decision === 'REJECTED' && (
                              <label className="mt-2 block text-xs text-slate-700">Rejection reason (required)
                                <textarea maxLength={2000} value={supervisorLeaveReasons[leave.id] ?? ''} disabled={isSaving}
                                  onChange={(event) => setSupervisorLeaveReasons((current) => ({ ...current, [leave.id]: event.target.value }))}
                                  className="mt-1 block w-52 rounded border border-slate-300 px-2 py-1.5" />
                              </label>
                            )}
                          </td>
                          <td className="px-3 py-4 text-right">
                            <button
                              type="button"
                              disabled={!decision || savingSupervisorLeaveId !== null}
                              onClick={() => void saveSupervisorLeaveDecision(leave.id)}
                              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 focus:outline-none focus:ring-2 focus:ring-indigo-300 disabled:cursor-not-allowed disabled:opacity-50"
                            >
                              {isSaving ? 'Saving…' : 'Save'}
                            </button>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}

        {canReviewTeamAttendance && isInvalidAttendancePanelOpen && (
          <section className="mt-6 rounded-2xl border border-amber-200 bg-white p-6 shadow-sm">
            <AttendanceDeadlines scope="team" />
            <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
              <div>
                <h2 className="text-lg font-extrabold text-slate-900">Invalid Attendance</h2>
                <p className="mt-1 text-sm text-slate-500">
                  Review attendance recorded without an administrator-approved browser for employees assigned to you.
                </p>
              </div>
              <span className="w-fit rounded-full bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-700">
                {isLoadingInvalidAttendance ? '…' : invalidAttendanceError ? 'Unavailable' : `${supervisorInvalidAttendance.length} awaiting approval`}
              </span>
            </div>

            {invalidAttendanceError && (
              <p role="alert" className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
                {invalidAttendanceError}
              </p>
            )}
            {isLoadingInvalidAttendance ? (
              <p className="mt-5 text-sm text-slate-500">Loading invalid attendance…</p>
            ) : invalidAttendanceError && supervisorInvalidAttendance.length === 0 ? null
            : supervisorInvalidAttendance.length === 0 ? (
              <p className="mt-5 rounded-lg bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">
                There are no invalid attendance records awaiting your approval.
              </p>
            ) : (
              <div className="mt-5 overflow-x-auto">
                <table className="w-full min-w-[760px] text-left text-sm">
                  <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400">
                    <tr>
                      <th className="px-3 py-3">Employee</th>
                      <th className="px-3 py-3">Work date</th>
                      <th className="px-3 py-3">Clock in</th>
                      <th className="px-3 py-3">Clock out</th>
                      <th className="px-3 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {supervisorInvalidAttendance.map((record) => {
                      const isSaving = savingInvalidAttendanceId === record.id
                      return (
                        <tr key={record.id}>
                          <td className="px-3 py-3">
                            <p className="font-semibold text-slate-900">{record.employee_name}</p>
                            <p className="text-xs text-slate-500">{record.employee_code}</p>
                          </td>
                          <td className="px-3 py-3 text-slate-600">
                            {new Date(`${record.work_date}T00:00:00+08:00`).toLocaleDateString('en-PH', { timeZone: 'Asia/Manila' })}
                          </td>
                          <td className="px-3 py-3 text-slate-600">
                            {record.time_in ? new Date(record.time_in).toLocaleTimeString('en-PH', { timeZone: 'Asia/Manila', hour: '2-digit', minute: '2-digit' }) : '—'}
                          </td>
                          <td className="px-3 py-3 text-slate-600">
                            {record.time_out ? new Date(record.time_out).toLocaleTimeString('en-PH', { timeZone: 'Asia/Manila', hour: '2-digit', minute: '2-digit' }) : '—'}
                          </td>
                          <td className="px-3 py-3 text-right">
                            <button
                              type="button"
                              disabled={savingInvalidAttendanceId !== null}
                              onClick={() => void approveInvalidAttendance(record.id)}
                              className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-emerald-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
                            >
                              {isSaving ? 'Approving…' : 'Approve'}
                            </button>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}

        {isAdmin && role === 'administrator' && isPendingListOpen && (
          <section className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
              <div>
                <h2 className="text-lg font-extrabold text-slate-900">Pending device reviews</h2>
                <p className="mt-1 text-sm text-slate-500">
                  Review the device and its associated employee, choose a decision, then save it.
                </p>
                {busyDeviceDecisions.size > 0 && (
                  <p role="status" className="mt-1 text-sm text-slate-600">Saving an existing-device decision; please wait.</p>
                )}
                {snapshotRefreshedAt && (
                  <p className="mt-1 text-xs text-slate-400">
                    Snapshot refreshed {new Date(snapshotRefreshedAt).toLocaleString()} · updates every 5 minutes
                  </p>
                )}
              </div>
              <span className="w-fit rounded-full bg-amber-50 px-3 py-1 text-xs font-semibold text-amber-700">
                {pendingDevices.length} pending
              </span>
            </div>

            {deviceError && (
              <p role="alert" className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
                {deviceError}
              </p>
            )}

            {isLoadingDevices ? (
              <p className="mt-5 text-sm text-slate-500">Loading pending devices…</p>
            ) : deviceError && !hasLoadedDevices ? null : pendingDevices.length === 0 ? (
              <p className="mt-5 rounded-lg bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">
                There are no pending device registrations.
              </p>
            ) : (
              <div className="mt-5 overflow-x-auto">
                <table className="w-full min-w-[760px] text-left text-sm">
                  <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400">
                    <tr>
                      <th className="px-3 py-3">Employee</th>
                      <th className="px-3 py-3">Device</th>
                      <th className="px-3 py-3">Platform / details</th>
                      <th className="px-3 py-3">Submitted</th>
                      <th className="px-3 py-3">Decision</th>
                      <th className="px-3 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {pendingDevices.map((device) => {
                      const employeeName = device.employee_first_name && device.employee_last_name
                        ? `${device.employee_first_name} ${device.employee_last_name}`
                        : 'Employee record unavailable'
                      const draft = deviceReviewDrafts[device.id] ?? { status: '', reason: '' }
                      const isSaving = savingDeviceId === device.id
                      return (
                        <tr key={device.id} className="align-top">
                          <td className="px-3 py-4">
                            <p className="font-semibold text-slate-900">{employeeName}</p>
                            <p className="mt-1 text-xs text-slate-500">
                              {device.employee_no ?? device.employee_id ?? 'No employee linked'}
                            </p>
                          </td>
                          <td className="px-3 py-4">
                            <p className="font-semibold text-slate-900">{device.device_name || 'Unnamed device'}</p>
                            <p className="mt-1 break-all text-xs text-slate-500">{device.device_uuid}</p>
                            <p className="mt-1 text-xs text-slate-500">{device.registration_status}</p>
                          </td>
                          <td className="px-3 py-4 text-slate-600">
                            <p>{device.platform}</p>
                            <p className="mt-1 text-xs text-slate-500">
                              {[device.manufacturer, device.model, device.os_version, device.app_version]
                                .filter(Boolean)
                                .join(' · ') || 'No additional device details'}
                            </p>
                            <p className="mt-1 text-xs text-slate-500">
                              Enrollment IP: {device.enrollment_ip || 'Unavailable'}
                            </p>
                          </td>
                          <td className="px-3 py-4 text-slate-600">
                            {device.created_at ? new Date(device.created_at).toLocaleString() : '—'}
                          </td>
                          <td className="px-3 py-4">
                            <label className="sr-only" htmlFor={`device-decision-${device.id}`}>
                              Review decision for {employeeName}
                            </label>
                            <select
                              id={`device-decision-${device.id}`}
                              value={draft.status}
                              disabled={isSaving}
                              onChange={(event) => updateDeviceDraft(device.id, {
                                status: event.target.value as DeviceReviewStatus | '',
                              })}
                              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100 disabled:opacity-50"
                            >
                              <option value="">Select decision</option>
                              <option value="APPROVED">Approve</option>
                              <option value="REJECTED">Reject</option>
                              <option value="REVOKED">Revoke</option>
                            </select>
                            {draft.status === 'REVOKED' && (
                              <div className="mt-2">
                                <label
                                  className="mb-1 block text-xs font-semibold text-slate-600"
                                  htmlFor={`device-revocation-reason-${device.id}`}
                                >
                                  Revocation reason (required)
                                </label>
                                <textarea
                                  id={`device-revocation-reason-${device.id}`}
                                  value={draft.reason}
                                  disabled={isSaving}
                                  maxLength={1000}
                                  rows={2}
                                  onChange={(event) => updateDeviceDraft(device.id, { reason: event.target.value })}
                                  className="w-56 rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-700 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100 disabled:opacity-50"
                                />
                              </div>
                            )}
                          </td>
                          <td className="px-3 py-4">
                            <div className="flex items-start justify-end gap-2">
                              <ApprovedDevicesToggle
                                employeeId={device.employee_id}
                                employeeName={employeeName}
                                pendingDeviceId={device.id}
                                disabled={savingDeviceId !== null}
                                onBusyChange={(busy) => setDeviceDecisionBusy(device.id, busy)}
                              />
                              <button
                                type="button"
                                disabled={
                                  savingDeviceId !== null
                                  || busyDeviceDecisions.has(device.id)
                                  || !draft.status
                                  || (draft.status === 'REVOKED' && !draft.reason.trim())
                                }
                                onClick={() => void saveDeviceReview(device.id)}
                                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 focus:outline-none focus:ring-2 focus:ring-indigo-300 disabled:cursor-not-allowed disabled:opacity-50"
                                aria-label={`Save review for ${employeeName}`}
                              >
                                {isSaving ? 'Saving…' : 'Save'}
                              </button>
                            </div>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}

        <div className="mt-4">
          <div className="space-y-4">
            {role === 'employee' ? (
              <>
                {employeePanel === 'balances' && hasPermission('leave.read_own') && (
                  <div id="employee-balances">
                    <LeaveBalanceGrid
                      balances={dashboardLeaveBalances}
                      isLoading={isLoadingLeaveDashboard}
                      error={leaveDashboardError}
                      refreshedAt={leaveDashboardRefreshedAt}
                    />
                  </div>
                )}
                {employeePanel === 'hours' && hasPermission('attendance.read_own') && (
                  <div id="employee-hours">
                    {recentAttendanceError ? (
                      <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">{recentAttendanceError}</p>
                    ) : (
                      <WorkHoursCard
                        hours={data.workHours}
                        weeklyHoursWorked={weeklyHoursWorked}
                        isWeeklyHoursLoading={isLoadingRecentAttendance}
                      />
                    )}
                  </div>
                )}
                {employeePanel === 'absences' && hasPermission('attendance.read_own') && (
                  <RecordedAbsencesPanel dates={recordedAbsenceDates} isLoading={isLoadingRecentAttendance} error={recentAttendanceError} />
                )}
                {employeePanel === 'attendance' && hasPermission('attendance.read_own') && (
                  <div id="employee-attendance">
                    <RecentAttendanceTable
                      entries={recentAttendance}
                      isLoading={isLoadingRecentAttendance}
                      error={recentAttendanceError}
                      refreshedAt={attendanceSnapshotRefreshedAt}
                      initiallyExpanded
                    />
                  </div>
                )}
                {employeePanel === 'leave' && hasPermission('leave.read_own') && (
                  <div id="employee-leave" className="space-y-3">
                    {leaveDashboardError && <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-700">{leaveDashboardError}</p>}
                    {isLoadingLeaveDashboard ? <p role="status" className="text-sm text-slate-500">Loading leave requests…</p> : leaveDashboardError && dashboardLeaveRequests.length === 0 ? null :
                      <LeaveRequestsCard
                        requests={dashboardLeaveRequests}
                        onApply={hasPermission('leave.submit') ? () => onNavigate?.('leave-application') : undefined}
                        onCorrection={hasPermission('attendance.correct_own') ? () => toggleEmployeePanel('correction') : undefined}
                        correctionOpen={isCorrectionFilingOpen}
                      />}
                  </div>
                )}
                {isCorrectionFilingOpen && hasPermission('attendance.correct_own') && (
                  <div id="employee-attendance-correction">
                    <AttendanceCorrectionsPanel scope="own" />
                  </div>
                )}
                {employeePanel === 'updates' && (
                  <div id="employee-updates" className="grid items-start gap-4 lg:grid-cols-2">
                    <HolidaysCard holidays={upcomingHolidays} isLoading={isLoadingUpcomingHolidays} error={upcomingHolidaysError} />
                    <AnnouncementsCard announcements={announcements} isLoading={isLoadingAnnouncements} error={announcementsError} />
                  </div>
                )}
              </>
            ) : role === 'supervisor' || role === 'manager' ? (
              <>
                <section hidden={!isTeamHoursOpen} aria-label="Team hours details" className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                  <button
                    type="button"
                    onClick={() => toggleTeamReview(isTeamHoursOpen, () => setIsTeamHoursOpen(true))}
                    aria-expanded={isTeamHoursOpen}
                    aria-controls="team-hours-this-week"
                    className="flex w-full items-center justify-between gap-3 text-left"
                  >
                    <span>
                      <span className="block text-sm font-semibold text-slate-900">Team hours this week</span>
                      <span className="mt-1 block text-xs text-slate-500">Recorded hours for current direct reports.</span>
                    </span>
                    <ChevronDown className={`h-5 w-5 shrink-0 text-slate-500 transition-transform ${isTeamHoursOpen ? 'rotate-180' : ''}`} />
                  </button>
                  {teamDashboardError && (
                    <p role="alert" className="mt-4 text-sm text-rose-700">{teamDashboardError}</p>
                  )}
                  <div id="team-hours-this-week" hidden={!isTeamHoursOpen}>
                    {isLoadingTeamDashboard && !teamDashboardSnapshot ? (
                        <p role="status" className="mt-5 text-sm text-slate-500">Loading team hours…</p>
                      ) : teamDashboardSnapshot?.weekly_hours.length ? (
                        <div className="mt-4 overflow-x-auto">
                          <table className="w-full min-w-[520px] text-left text-sm">
                            <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400">
                              <tr>
                                <th className="px-3 py-3">Employee</th>
                                <th className="px-3 py-3 text-right">Hours recorded</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100">
                              {teamDashboardSnapshot.weekly_hours.map((employee) => (
                                <tr key={employee.employee_id}>
                                  <td className="px-3 py-3">
                                    <p className="font-semibold text-slate-900">{employee.employee_name}</p>
                                    <p className="text-xs text-slate-500">{employee.employee_code}</p>
                                  </td>
                                  <td className="px-3 py-3 text-right text-slate-700">
                                    {formatWeeklyHours(employee.minutes_worked / 60)}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      ) : !teamDashboardError ? (
                        <p className="mt-5 rounded-lg bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">
                          No team hours have been recorded this week.
                        </p>
                      ) : null}
                  </div>
                </section>
                {role === 'supervisor' && hasSupervisorRoleCode && canReviewTeamAttendance && (
                  <div id="team-punch-locations" hidden={!isTeamLocationsOpen}>
                    <SupervisorAttendanceLocationsPanel />
                  </div>
                )}
              </>
            ) : null}
          </div>

        </div>
      </main>
    </div>
  )
}

import { useEffect, useState } from 'react'
import TopNav, { type NavView } from '../components/dashboard/TopNav'
import { useLogout } from '../hooks/useLogout'
import { fetchRegisteredMobileDevices, revokeMobileDevice, type RegisteredMobileDeviceRecord } from '../lib/deviceApi'

interface Props {
  employeeName: string
  onNavigate?: (view: NavView) => void
  onLoggedOut?: () => void
}

function displayTime(value: string | null) {
  return value ? new Date(value).toLocaleString('en-PH', { timeZone: 'Asia/Manila' }) : 'Not recorded'
}

export default function MobileDevices({ employeeName, onNavigate, onLoggedOut }: Props) {
  const { logout } = useLogout({ onLoggedOut })
  const [devices, setDevices] = useState<RegisteredMobileDeviceRecord[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [reasons, setReasons] = useState<Record<string, string>>({})
  const [savingId, setSavingId] = useState<string | null>(null)
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    let active = true
    fetchRegisteredMobileDevices()
      .then((result) => { if (active) setDevices(result) })
      .catch((cause) => { if (active) setError(cause instanceof Error ? cause.message : 'Could not load registered mobile devices.') })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [refreshKey])

  async function revoke(device: RegisteredMobileDeviceRecord) {
    if (savingId) return
    setError(null)
    setNotice(null)
    const reason = reasons[device.id]?.trim()
    if (!reason) {
      setError('Enter a reason before revoking a device.')
      return
    }
    const name = device.device_name || device.device_uuid
    if (!window.confirm(`Revoke attendance access for ${name} (${device.employee_no ?? 'no employee code'})? This blocks new attendance requests from this device.`)) return
    setSavingId(device.id)
    try {
      const updated = await revokeMobileDevice(device.id, reason)
      setDevices((current) => current.map((item) => item.id === device.id ? { ...item, ...updated } : item))
      setNotice(`Attendance access revoked for ${name}.`)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not revoke this mobile device.')
    } finally {
      setSavingId(null)
    }
  }

  const query = search.trim().toLowerCase()
  const visibleDevices = devices.filter((device) =>
    (!status || device.registration_status === status)
    && (!query || [
      device.employee_no, device.employee_first_name, device.employee_last_name,
      `${device.employee_first_name ?? ''} ${device.employee_last_name ?? ''}`,
      device.device_name, device.device_uuid, device.manufacturer, device.model, device.platform,
    ].some((value) => value?.toLowerCase().includes(query))),
  )

  return (
    <div className="min-h-screen bg-slate-50">
      <TopNav employeeName={employeeName} activeView="mobile-devices" onNavigate={onNavigate} onSignOut={logout} />
      <main className="space-y-5 p-6">
        <h1 className="text-2xl font-bold text-slate-900">Registered Mobile Devices</h1>
        <p className="text-sm text-slate-600">System Admins can view Android and iOS registrations across all statuses and revoke attendance access. Revocation does not delete attendance history or uninstall the app. Times below are Philippine time.</p>
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1 text-sm font-semibold">Search employee or device
            <input type="search" value={search} onChange={(event) => setSearch(event.target.value)}
              className="rounded-lg border border-slate-300 p-2" placeholder="Employee code, name, or device" />
          </label>
          <label className="flex flex-col gap-1 text-sm font-semibold">Registration status
            <select value={status} onChange={(event) => setStatus(event.target.value)} className="rounded-lg border border-slate-300 p-2">
              <option value="">All statuses</option>
              {['PENDING', 'APPROVED', 'REJECTED', 'REVOKED'].map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
          </label>
          <button type="button" disabled={loading || savingId !== null} onClick={() => {
            setNotice(null); setError(null); setLoading(true); setRefreshKey((current) => current + 1)
          }}
            className="rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-2 text-sm font-semibold text-indigo-700 disabled:opacity-50">Refresh</button>
        </div>
        {error && <p role="alert" className="rounded-lg bg-rose-50 p-3 text-rose-700">{error}</p>}
        {notice && <p role="status" className="rounded-lg bg-emerald-50 p-3 text-emerald-700">{notice}</p>}
        {loading ? <p className="text-sm text-slate-500">Loading registered mobile devices...</p> : error && devices.length === 0 ? null : (
          <div className="overflow-x-auto rounded-xl bg-white p-5 shadow-sm">
            <p className="mb-3 text-sm text-slate-600">Showing {visibleDevices.length} of {devices.length} registered mobile devices.</p>
            <table className="w-full text-left text-sm">
              <thead><tr>{['Employee', 'Device', 'Platform / app', 'Status', 'Registered / last seen', 'Revocation'].map((label) => <th key={label} className="p-3">{label}</th>)}</tr></thead>
              <tbody>{visibleDevices.map((device) => (
                <tr key={device.id} className="border-t align-top">
                  <td className="p-3">
                    <p className="font-semibold">{[device.employee_first_name, device.employee_last_name].filter(Boolean).join(' ') || 'No employee linked'}</p>
                    <p className="mt-1 text-slate-500">{device.employee_no ?? device.employee_id ?? 'Employee code unavailable'}</p>
                  </td>
                  <td className="p-3">
                    <p className="font-semibold">{device.device_name || 'Unnamed device'}</p>
                    <p className="mt-1 break-all text-xs text-slate-500">{device.device_uuid}</p>
                    <p className="mt-1 text-slate-500">{[device.manufacturer, device.model].filter(Boolean).join(' ')}</p>
                  </td>
                  <td className="p-3">{device.platform}<br />OS: {device.os_version ?? 'Unavailable'}<br />App: {device.app_version ?? 'Unavailable'}</td>
                  <td className="p-3">{device.registration_status}{!device.is_active && <p className="mt-1 text-amber-700">Inactive</p>}</td>
                  <td className="p-3">{displayTime(device.created_at)}<br /><span className="text-slate-500">Last seen: {displayTime(device.last_seen_at)}</span></td>
                  <td className="min-w-60 p-3">
                    {device.registration_status === 'REVOKED' ? (
                      <><p className="font-semibold text-rose-700">Revoked: {displayTime(device.revoked_at)}</p><p className="mt-1 whitespace-pre-wrap">{device.revocation_reason ?? 'Reason not recorded'}</p></>
                    ) : (
                      <>
                        <label className="block text-sm font-medium">Revocation reason
                          <textarea maxLength={2000} value={reasons[device.id] ?? ''} disabled={savingId !== null}
                            onChange={(event) => { const value = event.target.value; setReasons((current) => ({ ...current, [device.id]: value })) }}
                            className="mt-1 block w-full rounded-lg border border-slate-300 p-2" />
                        </label>
                        <button type="button" disabled={savingId !== null || !reasons[device.id]?.trim()} onClick={() => void revoke(device)}
                          className="mt-2 rounded-lg border border-rose-200 px-3 py-2 font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50">{savingId === device.id ? 'Revoking...' : 'Revoke device'}</button>
                      </>
                    )}
                  </td>
                </tr>
              ))}</tbody>
            </table>
            {!error && visibleDevices.length === 0 && <p className="mt-4 text-slate-500">{devices.length ? 'No devices match your search or status filter.' : 'No registered mobile devices.'}</p>}
          </div>
        )}
      </main>
    </div>
  )
}

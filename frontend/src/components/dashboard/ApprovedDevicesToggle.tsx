import { useEffect, useRef, useState } from 'react'
import { MoreVertical } from 'lucide-react'
import { fetchApprovedEmployeeDevices, reviewExistingDevice, type DeviceRecord } from '../../lib/deviceApi'

type Result = { devices: DeviceRecord[]; error: null } | { devices: null; error: string }
type Decision = 'RETAIN' | 'REVOKE' | ''

export default function ApprovedDevicesToggle({ employeeId, employeeName, pendingDeviceId, disabled, onBusyChange }: {
  employeeId: string | null
  employeeName: string
  pendingDeviceId: string
  disabled: boolean
  onBusyChange: (busy: boolean) => void
}) {
  const [open, setOpen] = useState(false)
  const [result, setResult] = useState<Result | null>(null)
  const [decisions, setDecisions] = useState<Record<string, Decision>>({})
  const [reasons, setReasons] = useState<Record<string, string>>({})
  const [savingId, setSavingId] = useState<string | null>(null)
  const savingRef = useRef(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  useEffect(() => {
    if (!open || !employeeId) return
    let current = true
    fetchApprovedEmployeeDevices(employeeId)
      .then((devices) => { if (current) setResult({ devices, error: null }) })
      .catch((error: unknown) => {
        if (current) setResult({
          devices: null,
          error: error instanceof Error ? error.message : 'Could not load approved devices for this employee.',
        })
      })
    return () => { current = false }
  }, [open, employeeId])

  function toggle() {
    if (!open) {
      setResult(null)
      setDecisions({})
      setReasons({})
      setNotice(null)
      setActionError(null)
    }
    setOpen(!open)
  }

  async function saveDecision(device: DeviceRecord) {
    if (savingRef.current || disabled) return
    const decision = decisions[device.id]
    const name = device.device_name || device.device_uuid
    setNotice(null)
    setActionError(null)
    const reason = reasons[device.id]?.trim()
    if (!decision || (decision === 'REVOKE' && !reason)) return
    if (decision === 'REVOKE' && !window.confirm(`Revoke attendance access for ${name} (${employeeName})?`)) return
    savingRef.current = true
    onBusyChange(true)
    setSavingId(device.id)
    try {
      await reviewExistingDevice(device.id, pendingDeviceId, decision, reason)
      if (decision === 'REVOKE') {
        setResult((current) => current?.devices
          ? { devices: current.devices.filter((item) => item.id !== device.id), error: null }
          : current)
      }
      setDecisions((current) => ({ ...current, [device.id]: '' }))
      setNotice(decision === 'RETAIN'
        ? `${name} remains approved. The retain decision was recorded.`
        : `Attendance access revoked for ${name}.`)
    } catch (error) {
      setActionError(error instanceof Error ? error.message : 'Could not save this device decision.')
    } finally {
      setSavingId(null)
      savingRef.current = false
      onBusyChange(false)
    }
  }

  return (
    <div className="text-left">
      <button
        type="button"
        aria-label={`${open ? 'Hide' : 'Show'} approved devices for ${employeeName}`}
        aria-expanded={open}
        disabled={disabled || savingId !== null}
        onClick={toggle}
        className="rounded-lg border border-slate-200 bg-white p-2 text-slate-600 hover:bg-slate-50 disabled:opacity-50"
      >
        <MoreVertical className="h-4 w-4" aria-hidden="true" />
      </button>
      {open && (
        <div className="mt-2 w-64 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
          <p className="font-semibold text-slate-900">Approved devices</p>
          {notice && <p role="status" className="mt-2 text-emerald-700">{notice}</p>}
          {actionError && <p role="alert" className="mt-2 text-rose-700">{actionError}</p>}
          {!employeeId ? (
            <p className="mt-2 text-rose-700">No employee is linked to this request.</p>
          ) : !result ? (
            <p className="mt-2">Loading approved devices...</p>
          ) : result.devices === null ? (
            <p role="alert" className="mt-2 text-rose-700">{result.error}</p>
          ) : result.devices.length === 0 ? (
            <p className="mt-2">No approved devices for this employee.</p>
          ) : (
            <ul className="mt-2 space-y-3">
              {result.devices.map((device) => (
                <li key={device.id}>
                  <p className="font-semibold text-slate-800">{device.device_name || 'Unnamed device'}</p>
                  <p>{device.platform}{!device.is_active && ' · Inactive'}</p>
                  <p className="break-all">{device.device_uuid}</p>
                  <p>Last seen: {device.last_seen_at ? new Date(device.last_seen_at).toLocaleString() : 'Not recorded'}</p>
                  <label className="mt-2 block font-medium text-slate-700">
                    Device decision
                    <select
                      aria-label={`Decision for ${device.device_name || device.device_uuid}`}
                      value={decisions[device.id] || ''}
                      disabled={disabled || savingId !== null}
                      onChange={(event) => {
                        const value = event.target.value as Decision
                        setDecisions((current) => ({ ...current, [device.id]: value }))
                        setNotice(null)
                        setActionError(null)
                      }}
                      className="mt-1 block w-full rounded border border-slate-300 bg-white p-2"
                    >
                      <option value="">Select decision</option>
                      <option value="RETAIN">Retain</option>
                      <option value="REVOKE">Revoke</option>
                    </select>
                  </label>
                  {decisions[device.id] === 'REVOKE' && (
                    <label className="mt-2 block font-medium text-slate-700">
                      Revocation reason (required)
                      <textarea
                        value={reasons[device.id] || ''}
                        maxLength={2000}
                        disabled={disabled || savingId !== null}
                        onChange={(event) => {
                          const value = event.target.value
                          setReasons((current) => ({ ...current, [device.id]: value }))
                        }}
                        className="mt-1 block w-full rounded border border-slate-300 bg-white p-2"
                      />
                    </label>
                  )}
                  <button
                    type="button"
                    disabled={disabled || savingId !== null || !decisions[device.id]
                      || (decisions[device.id] === 'REVOKE' && !reasons[device.id]?.trim())}
                    onClick={() => void saveDecision(device)}
                    className="mt-2 rounded border border-slate-300 bg-white px-3 py-2 font-semibold text-slate-700 disabled:opacity-50"
                  >
                    {savingId === device.id ? 'Saving...' : 'Save device decision'}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}

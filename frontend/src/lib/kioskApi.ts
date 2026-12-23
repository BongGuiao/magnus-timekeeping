import axios from 'axios'
import { getOrCreateDeviceKey } from './attendanceDevice'
import { getAttendanceErrorMessage } from './attendanceApi'
import { apiClient } from './apiClient'
import type { ApiSuccessEnvelope, UserSummary } from '../types/auth'
import type { BreakResult, BreakType, ClockResult, LastAttendance } from '../types/attendance'
import type {
  KioskLivenessCapture, KioskLivenessChallenge, KioskLivenessFrame,
} from './faceBlinkDetection'

// Kiosk requests must never inherit an employee/admin bearer token.
const kioskClient = axios.create({ baseURL: '/attendance/kiosk', timeout: 30_000 })
const KEY_SCOPE = 'shared-kiosk-v1'
let identityRequest: ReturnType<typeof getOrCreateDeviceKey> | undefined

function kioskIdentity() {
  if (!identityRequest) {
    identityRequest = getOrCreateDeviceKey(KEY_SCOPE).finally(() => { identityRequest = undefined })
  }
  return identityRequest
}

export interface KioskDevice {
  id: string
  device_name: string
  status: 'PENDING' | 'APPROVED' | 'REVOKED'
  company_id: string | null
  location_id: string | null
  location_name?: string | null
  approved_at: string | null
  revoked_at: string | null
  last_seen_at: string | null
}

export interface KioskPairing {
  device_id: string
  status: KioskDevice['status']
  pairing_code: string | null
  pairing_expires_at: string
}

async function hashBytes(bytes: BufferSource): Promise<string> {
  const hash = await crypto.subtle.digest('SHA-256', bytes)
  return Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, '0')).join('')
}

async function challenge(purpose: 'STATUS' | 'IDENTIFY' | 'CLOCK' | 'BREAK', payload: string) {
  const { identity, key } = await kioskIdentity()
  const response = await kioskClient.post<ApiSuccessEnvelope<{ challenge_id: string; message: string }>>('/challenge', {
    device_id: identity.deviceUuid,
    purpose,
    payload_hash: await hashBytes(new TextEncoder().encode(payload)),
  })
  return { challenge: response.data.data, key, identity }
}

async function signChallenge(key: CryptoKey, message: string) {
  const signed = await crypto.subtle.sign(
    { name: 'ECDSA', hash: 'SHA-256' }, key, new TextEncoder().encode(message),
  )
  return btoa(String.fromCharCode(...new Uint8Array(signed)))
    .replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, '')
}

async function proof(purpose: 'STATUS' | 'IDENTIFY' | 'CLOCK' | 'BREAK', payload: string) {
  const issued = await challenge(purpose, payload)
  return {
    challenge_id: issued.challenge.challenge_id,
    signature: await signChallenge(issued.key.privateKey, issued.challenge.message),
  }
}

export async function enrollKiosk(deviceName: string): Promise<KioskPairing> {
  try {
    const { identity, key } = await kioskIdentity()
    const response = await kioskClient.post<ApiSuccessEnvelope<KioskPairing>>('/enroll', {
      device_id: identity.deviceUuid, device_name: deviceName.trim(), public_key_jwk: key.publicKeyJwk,
    })
    return response.data.data
  } catch (error) {
    throw new Error(getAttendanceErrorMessage(error, 'Could not register this kiosk.'))
  }
}

export async function fetchKioskStatus(): Promise<KioskDevice> {
  try {
    const response = await kioskClient.post<ApiSuccessEnvelope<KioskDevice>>('/status', await proof('STATUS', ''))
    return response.data.data
  } catch (error) {
    throw new Error(getAttendanceErrorMessage(error, 'Could not verify this kiosk. Check the network and device approval.'))
  }
}

export async function identifyKioskEmployee(employeeCode: string): Promise<{
  user: UserSummary
  last_attendance: LastAttendance | null
}> {
  try {
    const code = employeeCode.trim()
    const response = await kioskClient.post<ApiSuccessEnvelope<{
      user: UserSummary; last_attendance: LastAttendance | null
    }>>('/identify', { ...await proof('IDENTIFY', code), employee_code: code })
    const data = response.data.data
    if (
      !Object.prototype.hasOwnProperty.call(data, 'last_attendance')
      || (data.last_attendance !== null
        && data.last_attendance.next_action !== 'clock_in'
        && data.last_attendance.next_action !== 'clock_out')
    ) {
      throw new Error('The attendance server did not return the kiosk punch action. Restart or update the attendance backend.')
    }
    return data
  } catch (error) {
    throw new Error(getAttendanceErrorMessage(error, 'Could not identify this employee at this kiosk.'))
  }
}

async function prepareLiveness(
  purpose: 'CLOCK' | 'BREAK', userId: string, action: string,
): Promise<KioskLivenessChallenge> {
  const issued = await challenge(purpose, `${userId}\n${action}`)
  const liveness = issued.challenge as KioskLivenessChallenge
  if (
    !liveness.required_blinks
    || !liveness.minimum_interval_ms
    || (liveness.required_gesture !== 'look_left' && liveness.required_gesture !== 'look_right')
  ) {
    throw new Error('The kiosk server did not issue a live blink challenge. Update the attendance backend.')
  }
  return liveness
}

async function submitPunch<T>(
  path: string, purpose: 'CLOCK' | 'BREAK', file: File, userId: string, action: string,
  liveness: KioskLivenessCapture,
): Promise<T> {
  try {
    if (!liveness || liveness.frames.length === 0 || liveness.frames.at(-1)?.file !== file) {
      throw new Error('A complete live blink sequence is required for this kiosk punch.')
    }
    const frames = await Promise.all(liveness.frames.map(async (frame: KioskLivenessFrame) => ({
      hash: await hashBytes(await frame.file.arrayBuffer()),
      state: frame.state,
      captured_at: frame.captured_at,
    })))
    const evidence = JSON.stringify({
      frames,
      required_blinks: liveness.challenge.required_blinks,
      minimum_interval_ms: liveness.challenge.minimum_interval_ms,
      required_gesture: liveness.challenge.required_gesture,
    })
    const { key } = await kioskIdentity()
    const signature = await signChallenge(
      key.privateKey, `${liveness.challenge.message}\n${evidence}`,
    )
    const form = new FormData()
    for (const frame of liveness.frames) form.append('frames', frame.file, frame.file.name)
    form.append('user_id', userId)
    form.append('action', action)
    form.append('challenge_id', liveness.challenge.challenge_id)
    form.append('signature', signature)
    form.append('liveness', evidence)
    const response = await kioskClient.post<ApiSuccessEnvelope<T>>(path, form)
    return response.data.data
  } catch (error) {
    throw new Error(getAttendanceErrorMessage(error, 'Attendance was not confirmed. Check the connection and attendance before retrying.'))
  }
}

export const kioskAttendanceTransport = {
  identify: identifyKioskEmployee,
  prepareLiveness: (userId: string, action: string) =>
    prepareLiveness(action === 'clock_in' || action === 'clock_out' ? 'CLOCK' : 'BREAK', userId, action),
  clock: (file: File, userId: string, clockOut: boolean, liveness: KioskLivenessCapture) =>
    submitPunch<ClockResult>(
      '/clock', 'CLOCK', file, userId, clockOut ? 'clock_out' : 'clock_in', liveness,
    ),
  break: (file: File, userId: string, action: BreakType, liveness: KioskLivenessCapture) =>
    submitPunch<BreakResult>('/break', 'BREAK', file, userId, action, liveness),
}

export async function listKioskDevices(): Promise<KioskDevice[]> {
  const response = await apiClient.get<ApiSuccessEnvelope<KioskDevice[]>>('/attendance/kiosk/devices')
  return response.data.data
}

export async function fetchKioskCompany(): Promise<{ id: string; legal_name: string }> {
  const response = await apiClient.get<ApiSuccessEnvelope<{ id: string; legal_name: string }>>('/attendance/kiosk/company')
  return response.data.data
}

export async function approveKiosk(pairingCode: string, locationId: string): Promise<void> {
  await apiClient.post('/attendance/kiosk/approve', {
    pairing_code: pairingCode.trim().toUpperCase(), location_id: locationId,
  })
}

export async function revokeKiosk(deviceId: string): Promise<void> {
  await apiClient.post(`/attendance/kiosk/devices/${encodeURIComponent(deviceId)}/revoke`)
}

import { AxiosError } from 'axios'
import { apiClient } from './apiClient'
import type { ApiErrorEnvelope, ApiSuccessEnvelope } from '../types/auth'

export interface DeviceRecord {
  id: string
  device_uuid: string
  device_name: string | null
  enrollment_ip: string | null
  employee_id: string | null
  employee_no?: string | null
  employee_first_name?: string | null
  employee_last_name?: string | null
  platform: string
  manufacturer: string | null
  model: string | null
  os_version: string | null
  app_version: string | null
  registration_status: 'PENDING' | 'APPROVED' | 'REJECTED' | 'REVOKED'
  is_active: boolean
  created_at: string | null
  last_seen_at: string | null
}

export interface PendingDeviceSnapshot {
  devices: DeviceRecord[]
  refreshed_at: string
}

export interface RegisteredMobileDeviceRecord extends DeviceRecord {
  revoked_at: string | null
  revocation_reason: string | null
}

function rethrowApiError(error: unknown, fallback: string): never {
  if (error instanceof AxiosError) {
    const body = error.response?.data as ApiErrorEnvelope | undefined
    throw new Error(body?.detail ?? fallback)
  }
  throw error
}

export async function fetchPendingDeviceSnapshot(): Promise<PendingDeviceSnapshot> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<PendingDeviceSnapshot>>('/devices/pending-snapshot')
    return response.data.data
  } catch (error) {
    return rethrowApiError(error, 'Could not load the pending device dashboard snapshot.')
  }
}

export async function fetchApprovedEmployeeDevices(employeeId: string): Promise<DeviceRecord[]> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<DeviceRecord[]>>('/devices/approved', {
      params: { employee_id: employeeId },
    })
    return response.data.data
  } catch (error) {
    return rethrowApiError(error, 'Could not load approved devices for this employee.')
  }
}

export async function reviewExistingDevice(
  deviceId: string,
  pendingDeviceId: string,
  decision: 'RETAIN' | 'REVOKE',
  reason?: string,
): Promise<void> {
  try {
    const response = await apiClient.post<ApiSuccessEnvelope<{
      device_id: string
      decision: 'RETAIN' | 'REVOKE'
      registration_status: 'APPROVED' | 'REVOKED'
    }>>(`/devices/${deviceId}/review-decision`, {
      pending_device_id: pendingDeviceId,
      decision,
      ...(decision === 'REVOKE' ? { reason } : {}),
    })
    const result = response.data.data
    if (result.device_id !== deviceId || result.decision !== decision
      || result.registration_status !== (decision === 'RETAIN' ? 'APPROVED' : 'REVOKED')) {
      throw new Error('The server did not confirm the device decision. Refresh the list before trying again.')
    }
  } catch (error) {
    return rethrowApiError(error, 'Could not save this device decision.')
  }
}

export async function updateDeviceRegistration(
  deviceId: string,
  registrationStatus: Exclude<DeviceRecord['registration_status'], 'PENDING'>,
  revocationReason?: string,
): Promise<DeviceRecord> {
  try {
    const response = await apiClient.put<ApiSuccessEnvelope<DeviceRecord>>('/devices/update', {
      id: deviceId,
      registration_status: registrationStatus,
      ...(registrationStatus === 'REVOKED' ? { revocation_reason: revocationReason } : {}),
    })
    return response.data.data
  } catch (error) {
    return rethrowApiError(error, `Could not set this device to ${registrationStatus}.`)
  }
}

export async function fetchRegisteredMobileDevices(): Promise<RegisteredMobileDeviceRecord[]> {
  try {
    const response = await apiClient.get<ApiSuccessEnvelope<RegisteredMobileDeviceRecord[]>>('/devices/mobile')
    return response.data.data
  } catch (error) {
    return rethrowApiError(error, 'Could not load registered mobile devices.')
  }
}

export async function revokeMobileDevice(deviceId: string, reason: string): Promise<RegisteredMobileDeviceRecord> {
  try {
    const response = await apiClient.post<ApiSuccessEnvelope<RegisteredMobileDeviceRecord>>(
      `/devices/mobile/${deviceId}/revoke`, { reason },
    )
    const device = response.data.data
    if (device.id !== deviceId || device.registration_status !== 'REVOKED' || !device.revoked_at) {
      throw new Error('The server did not confirm device revocation. Refresh the list before trying again.')
    }
    return device
  } catch (error) {
    return rethrowApiError(error, 'Could not revoke this mobile device.')
  }
}

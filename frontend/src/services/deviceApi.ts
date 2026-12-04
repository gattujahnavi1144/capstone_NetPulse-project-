export type DeviceStatus = 'online' | 'offline'
export type DeviceType = string

export interface DeviceSummary {
  total_devices: number
  online_count: number
  offline_count: number
  device_types: string[]
}

export interface DeviceTypeCount {
  device_type: string
  device_count: number
}

export interface DeviceStatusCount {
  status: string
  device_count: number
}

export interface DeviceTypeStatusCount {
  device_type: string
  status: string
  device_count: number
}

export interface DeviceAlertCount {
  device_id: string
  name: string
  device_type: string
  status: string
  alert_count: number
}

export interface LatestDeviceAlert {
  alert_id: number
  device_id: string
  device_name: string | null
  message: string
  timestamp: string
}

export interface DeviceAnalytics {
  total_devices: number
  online_devices: number
  offline_devices: number
  device_counts_by_type: DeviceTypeCount[]
  device_counts_by_status: DeviceStatusCount[]
  device_counts_by_type_and_status: DeviceTypeStatusCount[]
  total_alerts: number
  alerts_per_device: DeviceAlertCount[]
  repeated_alert_devices: DeviceAlertCount[]
  latest_alerts: LatestDeviceAlert[]
}

export interface Device {
  device_id: string
  name: string
  device_type: DeviceType
  ip_address: string
  status: DeviceStatus
}

export interface DeviceCreatePayload {
  device_id?: string
  name: string
  device_type: DeviceType
  ip_address: string
  status: DeviceStatus
}

export interface DeviceFilters {
  search?: string
  status?: DeviceStatus
  device_type?: DeviceType
  limit?: number
  offset?: number
}

function isDevice(value: unknown): value is Device {
  if (typeof value !== 'object' || value === null) return false

  const record = value as Record<string, unknown>
  return (
    typeof record.device_id === 'string' &&
    typeof record.name === 'string' &&
    typeof record.device_type === 'string' &&
    record.device_type.trim().length > 0 &&
    typeof record.ip_address === 'string' &&
    (record.status === 'online' || record.status === 'offline')
  )
}

export function isDeviceList(value: unknown): value is Device[] {
  return Array.isArray(value) && value.every(isDevice)
}

export function isDeviceResponse(value: unknown): value is Device {
  return isDevice(value)
}

export function isDeviceSummary(value: unknown): value is DeviceSummary {
  if (typeof value !== 'object' || value === null) return false
  const record = value as Record<string, unknown>
  return (
    typeof record.total_devices === 'number' &&
    typeof record.online_count === 'number' &&
    typeof record.offline_count === 'number' &&
    Array.isArray(record.device_types) &&
    record.device_types.every((type: unknown) => typeof type === 'string')
  )
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function isDeviceAlertCount(value: unknown): value is DeviceAlertCount {
  if (!isRecord(value)) return false
  return (
    typeof value.device_id === 'string' &&
    typeof value.name === 'string' &&
    typeof value.device_type === 'string' &&
    typeof value.status === 'string' &&
    typeof value.alert_count === 'number'
  )
}

export function isDeviceAnalytics(value: unknown): value is DeviceAnalytics {
  if (!isRecord(value)) return false
  return (
    typeof value.total_devices === 'number' &&
    typeof value.online_devices === 'number' &&
    typeof value.offline_devices === 'number' &&
    Array.isArray(value.device_counts_by_type) &&
    value.device_counts_by_type.every(
      (item: unknown) => isRecord(item) && typeof item.device_type === 'string' && typeof item.device_count === 'number',
    ) &&
    Array.isArray(value.device_counts_by_status) &&
    value.device_counts_by_status.every(
      (item: unknown) => isRecord(item) && typeof item.status === 'string' && typeof item.device_count === 'number',
    ) &&
    Array.isArray(value.device_counts_by_type_and_status) &&
    value.device_counts_by_type_and_status.every(
      (item: unknown) =>
        isRecord(item) &&
        typeof item.device_type === 'string' &&
        typeof item.status === 'string' &&
        typeof item.device_count === 'number',
    ) &&
    typeof value.total_alerts === 'number' &&
    Array.isArray(value.alerts_per_device) &&
    value.alerts_per_device.every(isDeviceAlertCount) &&
    Array.isArray(value.repeated_alert_devices) &&
    value.repeated_alert_devices.every(isDeviceAlertCount) &&
    Array.isArray(value.latest_alerts) &&
    value.latest_alerts.every(
      (item: unknown) =>
        isRecord(item) &&
        typeof item.alert_id === 'number' &&
        typeof item.device_id === 'string' &&
        (typeof item.device_name === 'string' || item.device_name === null) &&
        typeof item.message === 'string' &&
        typeof item.timestamp === 'string',
    )
  )
}

async function getErrorMessage(response: Response): Promise<string> {
  const body: unknown = await response.json().catch(() => null)
  if (typeof body !== 'object' || body === null || !('detail' in body)) {
    return `Request failed with HTTP ${response.status}.`
  }

  const detail = body.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    const messages = detail.flatMap((item: unknown) => {
      if (typeof item === 'object' && item !== null && 'msg' in item && typeof item.msg === 'string') {
        return [item.msg]
      }
      return []
    })
    if (messages.length > 0) return messages.join(' ')
  }

  return `Request failed with HTTP ${response.status}.`
}

async function requestJson(path: string, init?: RequestInit): Promise<unknown> {
  const response = await fetch(path, init)
  if (!response.ok) throw new Error(await getErrorMessage(response))
  return response.json() as Promise<unknown>
}

export function fetchDevices(
  filters: DeviceFilters = {},
  signal?: AbortSignal,
): Promise<unknown> {
  const params = new URLSearchParams()
  const search = filters.search?.trim()
  if (search) params.set('search', search)
  if (filters.status) params.set('status', filters.status)
  if (filters.device_type) params.set('device_type', filters.device_type)
  if (filters.limit !== undefined) params.set('limit', String(filters.limit))
  if (filters.offset !== undefined) params.set('offset', String(filters.offset))

  const query = params.toString()
  return requestJson(query ? `/devices?${query}` : '/devices', { signal })
}

export function fetchDeviceSummary(signal?: AbortSignal): Promise<unknown> {
  return requestJson('/devices/summary', { signal })
}

export function fetchDeviceAnalytics(signal?: AbortSignal): Promise<unknown> {
  return requestJson('/analytics/devices', { signal })
}

export function createDevice(payload: DeviceCreatePayload): Promise<unknown> {
  return requestJson('/devices', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}

export function updateDeviceStatus(deviceId: string, status: DeviceStatus): Promise<unknown> {
  return requestJson(`/devices/${encodeURIComponent(deviceId)}/status`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ status }),
  })
}
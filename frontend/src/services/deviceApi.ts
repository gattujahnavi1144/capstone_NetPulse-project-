export type DeviceStatus = 'online' | 'offline'
export type DeviceType = string

export interface DeviceSummary {
  total_devices: number
  online_count: number
  offline_count: number
  device_types: string[]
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
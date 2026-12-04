import { useEffect, useState, type FormEvent } from 'react'
import { Activity, Box, ChevronLeft, ChevronRight, CircleAlert, CircleCheck, LogOut, Network, Plus, Router, Search, Server, X } from 'lucide-react'
import './App.css'
import { useAuth, type AuthSession } from './auth/authContext'
import { LoginPage } from './auth/LoginPage'
import {
  createDevice,
  fetchDeviceAnalytics,
  fetchDeviceSummary,
  fetchDevices,
  isDeviceAnalytics,
  isDeviceList,
  isDeviceResponse,
  isDeviceSummary,
  updateDeviceStatus,
} from './services/deviceApi'
import type {
  Device,
  DeviceAnalytics,
  DeviceCreatePayload,
  DeviceFilters,
  DeviceStatus,
} from './services/deviceApi'

type LoadState = 'loading' | 'success' | 'error'
type SubmitState = 'idle' | 'submitting'
const PAGE_SIZE = 10

const deviceTypeIcons = new Map<string, typeof Router>([
  ['router', Router],
  ['switch', Network],
  ['server', Server],
])

const emptyDeviceForm: DeviceCreatePayload = {
  name: '',
  device_type: '',
  ip_address: '',
  status: 'online',
}

function isValidIPv4(address: string): boolean {
  const octets = address.split('.')
  return (
    octets.length === 4 &&
    octets.every((octet) => {
      if (!/^(0|[1-9]\d{0,2})$/.test(octet)) return false
      return Number(octet) <= 255
    })
  )
}

function Dashboard({ session, logout }: { session: AuthSession, logout: () => void }) {
  const { api, user } = session
  const isAdmin = user.role === 'admin'
  const [allDevices, setAllDevices] = useState<Device[]>([])
  const [devices, setDevices] = useState<Device[]>([])
  const [deviceTypes, setDeviceTypes] = useState<string[]>([])
  const [analytics, setAnalytics] = useState<DeviceAnalytics | null>(null)
  const [analyticsLoadState, setAnalyticsLoadState] = useState<LoadState>('loading')
  const [analyticsError, setAnalyticsError] = useState('')
  const [loadState, setLoadState] = useState<LoadState>('loading')
  const [errorMessage, setErrorMessage] = useState('')
  const [hasLoadedInventory, setHasLoadedInventory] = useState(false)
  const [searchTerm, setSearchTerm] = useState('')
  const [selectedStatus, setSelectedStatus] = useState<'all' | DeviceStatus>('all')
  const [selectedType, setSelectedType] = useState('')
  const [page, setPage] = useState(0)
  const [hasNextPage, setHasNextPage] = useState(false)
  const [refreshKey, setRefreshKey] = useState(0)
  const [isFormOpen, setIsFormOpen] = useState(false)
  const [formValues, setFormValues] = useState<DeviceCreatePayload>(emptyDeviceForm)
  const [submitState, setSubmitState] = useState<SubmitState>('idle')
  const [formError, setFormError] = useState('')
  const [successMessage, setSuccessMessage] = useState('')
  const [updatingDevices, setUpdatingDevices] = useState<Set<string>>(new Set())
  const [statusError, setStatusError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    const filters: DeviceFilters = {
      ...(searchTerm.trim() ? { search: searchTerm.trim() } : {}),
      ...(selectedStatus !== 'all' ? { status: selectedStatus } : {}),
      ...(selectedType ? { device_type: selectedType } : {}),
    }
    async function loadDevices() {
      setLoadState('loading')
      try {
        const [allPayload, visiblePayload, nextPayload, summaryPayload] = await Promise.all([
          fetchDevices(api, {}, controller.signal),
          fetchDevices(api, { ...filters, limit: PAGE_SIZE, offset: page * PAGE_SIZE }, controller.signal),
          fetchDevices(api, { ...filters, limit: 1, offset: (page + 1) * PAGE_SIZE }, controller.signal),
          fetchDeviceSummary(api, controller.signal),
        ])

        if (!isDeviceList(allPayload) || !isDeviceList(visiblePayload) || !isDeviceList(nextPayload) || !isDeviceSummary(summaryPayload)) {
          throw new Error('The devices response has an unexpected format.')
        }
        if (controller.signal.aborted) return

        if (visiblePayload.length === 0 && page > 0) {
          setPage(0)
          return
        }

        setAllDevices(allPayload)
        setDevices(visiblePayload)
        setDeviceTypes(summaryPayload.device_types)
        setHasNextPage(nextPayload.length > 0)
        setHasLoadedInventory(true)
        setErrorMessage('')
        setLoadState('success')
      } catch (error: unknown) {
        if (controller.signal.aborted) return
        setErrorMessage(
          error instanceof Error ? error.message : 'Unable to load devices.',
        )
        setLoadState('error')
      }
    }

    void loadDevices()
    return () => controller.abort()
  }, [api, searchTerm, selectedStatus, selectedType, page, refreshKey])

  useEffect(() => {
    const controller = new AbortController()

    // Load analytics independently so its errors do not hide the inventory table.
    // refreshKey also reloads these values after successful device registration.
    async function loadAnalytics() {
      setAnalyticsLoadState('loading')
      try {
        const payload = await fetchDeviceAnalytics(api, controller.signal)
        if (!isDeviceAnalytics(payload)) {
          throw new Error('The analytics response has an unexpected format.')
        }
        if (controller.signal.aborted) return
        setAnalytics(payload)
        setAnalyticsError('')
        setAnalyticsLoadState('success')
      } catch (error: unknown) {
        if (controller.signal.aborted) return
        setAnalyticsError(
          error instanceof Error ? error.message : 'Unable to load device analytics.',
        )
        setAnalyticsLoadState('error')
      }
    }

    void loadAnalytics()
    return () => controller.abort()
  }, [api, refreshKey])

  const onlineCount = allDevices.filter((device) => device.status === 'online').length
  const offlineCount = allDevices.length - onlineCount
  // Pair normalized type totals with the API's grouped status counts for each bar.
  const typeAnalytics = analytics?.device_counts_by_type.map((typeCount) => {
    const onlineDevices = analytics.device_counts_by_type_and_status.find(
      (item) => item.device_type === typeCount.device_type && item.status === 'online',
    )?.device_count ?? 0
    const offlineDevices = analytics.device_counts_by_type_and_status.find(
      (item) => item.device_type === typeCount.device_type && item.status === 'offline',
    )?.device_count ?? 0
    return { ...typeCount, onlineDevices, offlineDevices }
  }) ?? []

  const hasFilters = Boolean(
    searchTerm.trim() || selectedStatus !== 'all' || selectedType,
  )

  function openRegistrationForm() {
    setFormValues({ ...emptyDeviceForm })
    setFormError('')
    setSuccessMessage('')
    setIsFormOpen(true)
  }

  function closeRegistrationForm() {
    if (submitState === 'submitting') return
    setIsFormOpen(false)
    setFormError('')
  }

  function updateFormValue<Key extends keyof DeviceCreatePayload>(
    key: Key,
    value: DeviceCreatePayload[Key],
  ) {
    setFormValues((current) => ({ ...current, [key]: value }))
    setFormError('')
  }

  function clearFilters() {
    setSearchTerm('')
    setSelectedStatus('all')
    setSelectedType('')
    setPage(0)
  }

  async function handleStatusChange(device: Device, status: DeviceStatus) {
    if (status === device.status || updatingDevices.has(device.device_id)) return

    setUpdatingDevices((current) => new Set(current).add(device.device_id))
    setStatusError('')
    setSuccessMessage('')
    try {
      const updated = await updateDeviceStatus(api, device.device_id, status)
      if (!isDeviceResponse(updated) || updated.device_id !== device.device_id || updated.status !== status) {
        throw new Error('The server returned an unexpected device response.')
      }
      setDevices((current) => current.map((item) => item.device_id === updated.device_id ? updated : item))
      setAllDevices((current) => current.map((item) => item.device_id === updated.device_id ? updated : item))
      setSuccessMessage(`${updated.name} is now ${updated.status}.`)
    } catch (error: unknown) {
      const message = error instanceof Error ? error.message : 'Unable to update device status.'
      setStatusError(`Could not update ${device.name}: ${message}`)
    } finally {
      setUpdatingDevices((current) => {
        const next = new Set(current)
        next.delete(device.device_id)
        return next
      })
      setRefreshKey((current) => current + 1)
    }
  }

  async function handleRegistration(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    if (!form.reportValidity()) return

    const normalizedIp = formValues.ip_address.trim()
    if (!isValidIPv4(normalizedIp)) {
      setFormError('Enter a valid IPv4 address.')
      return
    }

    const normalizedName = formValues.name.trim()
    if (!normalizedName) {
      setFormError('Device name is required.')
      return
    }

    const normalizedType = formValues.device_type.trim()
    if (!normalizedType) {
      setFormError('Device type is required.')
      return
    }

    const optionalDeviceId = formValues.device_id?.trim()
    const payload: DeviceCreatePayload = {
      name: normalizedName,
      device_type: normalizedType,
      ip_address: normalizedIp,
      status: formValues.status,
      ...(optionalDeviceId ? { device_id: optionalDeviceId } : {}),
    }

    setSubmitState('submitting')
    setFormError('')
    try {
      const created = await createDevice(api, payload)
      if (!isDeviceResponse(created)) {
        throw new Error('The server returned an unexpected device response.')
      }

      setIsFormOpen(false)
      setFormValues({ ...emptyDeviceForm })
      setSuccessMessage(`${created.name} was registered successfully.`)
      setRefreshKey((current) => current + 1)
    } catch (error: unknown) {
      setFormError(
        error instanceof Error ? error.message : 'Unable to register device.',
      )
    } finally {
      setSubmitState('idle')
    }
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="/" aria-label="NetPulse device inventory">
          <span className="brand-mark" aria-hidden="true"><Activity size={21} /></span>
          <span className="brand-name">NetPulse</span>
          <span className="brand-section">OPERATIONS</span>
        </a>
        <div className="header-actions">
        <div className="connection-state" aria-live="polite">
          <span className={`connection-dot connection-dot--${loadState}`} />
          <span>
            {loadState === 'loading'
              ? 'Connecting to API'
              : loadState === 'error'
                ? 'API unavailable'
                : 'API connected'}
          </span>
        </div>
        <span className="session-user"><strong>{user.username}</strong><span>{user.role}</span></span>
        <button type="button" className="logout-button" onClick={logout} title="Sign out"><LogOut size={16} aria-hidden="true" /> Sign out</button>
        </div>
      </header>

      <main className="dashboard">
        <section className="page-heading" aria-labelledby="page-title">
          <div>
            <p className="eyebrow">Infrastructure / Overview</p>
            <h1 id="page-title">Device inventory</h1>
            <p className="page-description">
              Live status of registered network equipment.
            </p>
          </div>
          <span className="source-label">
            <span className="source-marker" aria-hidden="true" />
            LIVE API DATA
          </span>
        </section>

        <section className="summary-grid" aria-label="Device summary">
          <article className="summary-card summary-card--total">
            <div className="summary-topline">
              <span className="summary-label">Total devices</span>
              <span className="summary-icon" aria-hidden="true"><Network size={20} /></span>
            </div>
            <strong className="summary-value" aria-live="polite">
              {hasLoadedInventory ? allDevices.length : '--'}
            </strong>
            <span className="summary-caption">Registered in NetPulse</span>
          </article>

          <article className="summary-card summary-card--online">
            <div className="summary-topline">
              <span className="summary-label">Online devices</span>
              <span className="summary-icon" aria-hidden="true"><CircleCheck size={20} /></span>
            </div>
            <strong className="summary-value" aria-live="polite">
              {hasLoadedInventory ? onlineCount : '--'}
            </strong>
            <span className="summary-caption">Reporting online</span>
          </article>

          <article className="summary-card summary-card--offline">
            <div className="summary-topline">
              <span className="summary-label">Offline devices</span>
              <span className="summary-icon" aria-hidden="true"><CircleAlert size={20} /></span>
            </div>
            <strong className="summary-value" aria-live="polite">
              {hasLoadedInventory ? offlineCount : '--'}
            </strong>
            <span className="summary-caption">Requiring attention</span>
          </article>
        </section>

        {/* All counts, bars, repeated rows, and alert cards below come from analytics API data. */}
        <section className="analytics-grid" aria-label="Device and alert analytics">
          <article className="analytics-panel" aria-labelledby="device-analytics-title">
            <div className="analytics-panel-heading">
              <div>
                <p className="eyebrow">Fleet distribution</p>
                <h2 id="device-analytics-title">Device Analytics</h2>
              </div>
              <span className="analytics-total">
                {analyticsLoadState === 'success' ? `${analytics?.total_devices ?? 0} devices` : '—'}
              </span>
            </div>
            {analyticsLoadState === 'loading' && (
              <p className="analytics-state" role="status">Loading device analytics…</p>
            )}
            {analyticsLoadState === 'error' && (
              <p className="analytics-state analytics-state--error" role="alert">
                Device analytics unavailable: {analyticsError}
              </p>
            )}
            {analyticsLoadState === 'success' && typeAnalytics.length === 0 && (
              <p className="analytics-state" role="status">No device data yet.</p>
            )}
            {analyticsLoadState === 'success' && typeAnalytics.length > 0 && (
              <div className="device-analytics-content">
                <div className="analytics-legend" aria-label="Device status legend">
                  <span><i className="legend-swatch legend-swatch--online" /> Online</span>
                  <span><i className="legend-swatch legend-swatch--offline" /> Offline</span>
                </div>
                <div className="type-bars">
                  {typeAnalytics.map((item) => (
                    <div className="type-bar-row" key={item.device_type}>
                      <div className="type-bar-heading">
                        <strong>{item.device_type}</strong>
                        <span>{item.device_count} total</span>
                      </div>
                      <div
                        className="stacked-bar"
                        role="img"
                        aria-label={`${item.device_type}: ${item.onlineDevices} online, ${item.offlineDevices} offline`}
                      >
                        <span
                          className="stacked-bar-online"
                          style={{ width: `${item.device_count ? item.onlineDevices / item.device_count * 100 : 0}%` }}
                        />
                        <span
                          className="stacked-bar-offline"
                          style={{ width: `${item.device_count ? item.offlineDevices / item.device_count * 100 : 0}%` }}
                        />
                      </div>
                      <div className="type-bar-counts">
                        <span>{item.onlineDevices} online</span>
                        <span>{item.offlineDevices} offline</span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </article>

          <article className="analytics-panel alert-analytics-panel" aria-labelledby="alert-analytics-title">
            <div className="analytics-panel-heading">
              <div>
                <p className="eyebrow">Event review</p>
                <h2 id="alert-analytics-title">Alert Analytics</h2>
              </div>
              <span className="analytics-total">
                {analyticsLoadState === 'success' ? `${analytics?.total_alerts ?? 0} total alerts` : '—'}
              </span>
            </div>
            {analyticsLoadState === 'loading' && (
              <p className="analytics-state" role="status">Loading alert analytics…</p>
            )}
            {analyticsLoadState === 'error' && (
              <p className="analytics-state analytics-state--error" role="alert">
                Alert analytics unavailable: {analyticsError}
              </p>
            )}
            {analyticsLoadState === 'success' && analytics && (
              <>
                <div className="alert-summary-stat">
                  <span>Devices with repeated alerts</span>
                  <strong>{analytics.repeated_alert_devices.length}</strong>
                </div>
                <section className="alert-analytics-section" aria-labelledby="repeated-alerts-title">
                  <h3 id="repeated-alerts-title">Repeated-alert devices</h3>
                  {analytics.repeated_alert_devices.length === 0 ? (
                    <p className="analytics-empty">No devices have repeated alerts.</p>
                  ) : (
                    <div className="analytics-table-scroll">
                      <table className="analytics-table">
                        <thead>
                          <tr><th>Device</th><th>Type</th><th>Alerts</th><th>Status</th></tr>
                        </thead>
                        <tbody>
                          {analytics.repeated_alert_devices.map((device) => (
                            <tr key={device.device_id}>
                              <td>
                                <strong>{device.name}</strong>
                                <span className="analytics-device-id">{device.device_id}</span>
                              </td>
                              <td>{device.device_type}</td>
                              <td>{device.alert_count}</td>
                              <td><span className={`analytics-status analytics-status--${device.status}`}>{device.status}</span></td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </section>
                <section className="alert-analytics-section" aria-labelledby="latest-alerts-title">
                  <h3 id="latest-alerts-title">Latest alerts</h3>
                  {analytics.latest_alerts.length === 0 ? (
                    <p className="analytics-empty">No alerts recorded.</p>
                  ) : (
                    <div className="latest-alert-list">
                      {analytics.latest_alerts.map((alert) => (
                        <article className="latest-alert" key={alert.alert_id}>
                          <div className="latest-alert-heading">
                            <strong>{alert.device_name ?? alert.device_id}</strong>
                            <time dateTime={alert.timestamp}>{new Date(alert.timestamp).toLocaleString()}</time>
                          </div>
                          <p>{alert.message}</p>
                        </article>
                      ))}
                    </div>
                  )}
                </section>
              </>
            )}
          </article>
        </section>

        {successMessage && (
          <p className="success-message" role="status">{successMessage}</p>
        )}

        <section className="inventory-section" aria-labelledby="inventory-title">
          <div className="inventory-heading">
            <div>
              <p className="eyebrow">Fleet records</p>
              <h2 id="inventory-title">All devices</h2>
            </div>
            <div className="inventory-actions">
              <span className="record-count" aria-live="polite">
                {loadState === 'success' ? `${devices.length} records` : '—'}
              </span>
              {isAdmin && <button
                className="add-device-button"
                type="button"
                onClick={openRegistrationForm}
              >
                <Plus size={16} aria-hidden="true" /> Add Device
              </button>}
            </div>
          </div>

          <div className="inventory-controls">
            <label className="search-field">
              <span className="visually-hidden">Search devices by name, ID, or IP address</span>
              <Search className="search-icon" size={17} aria-hidden="true" />
              <input
                type="search"
                aria-label="Search devices by name, ID, or IP address"
                placeholder="Search name, device ID, or IP"
                value={searchTerm}
                onChange={(event) => {
                  setPage(0)
                  setSearchTerm(event.target.value)
                }}
              />
            </label>
            <label className="filter-field">
              <span>Status</span>
              <select
                value={selectedStatus}
                onChange={(event) => {
                  setPage(0)
                  setSelectedStatus(event.target.value as 'all' | DeviceStatus)
                }}
              >
                <option value="all">All statuses</option>
                <option value="online">Online</option>
                <option value="offline">Offline</option>
              </select>
            </label>
            <label className="filter-field">
              <span>Device type</span>
              <select
                value={selectedType}
                onChange={(event) => {
                  setPage(0)
                  setSelectedType(event.target.value)
                }}
              >
                <option value="">All types</option>
                {deviceTypes.map((deviceType) => (
                  <option key={deviceType} value={deviceType}>{deviceType}</option>
                ))}
              </select>
            </label>
            {hasFilters && (
              <button
                className="clear-filters-button"
                type="button"
                onClick={clearFilters}
              >
                Clear filters
              </button>
            )}
          </div>

          {statusError && (
            <div className="state-message state-message--error" role="alert">
              <span>{statusError}</span>
            </div>
          )}

          {loadState === 'loading' && (
            <p className="state-message" role="status">Loading devices…</p>
          )}

          {loadState === 'error' && (
            <div className="state-message state-message--error" role="alert">
              <strong>Device inventory unavailable</strong>
              <span>{errorMessage}</span>
            </div>
          )}

          {loadState === 'success' && devices.length === 0 && (
            <p className="state-message" role="status">
              {hasFilters
                ? 'No devices match the current search and filters.'
                : 'No devices registered.'}
            </p>
          )}

          {loadState === 'success' && devices.length > 0 && (
            <div className="table-scroll">
              <table className="device-table">
                <caption className="visually-hidden">
                  NetPulse device inventory with identifiers, types, addresses and status
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Device ID</th>
                    <th scope="col">Name</th>
                    <th scope="col">Type</th>
                    <th scope="col">IP address</th>
                    <th scope="col">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {devices.map((device) => {
                    const typeKey = device.device_type.toLowerCase()
                    const DeviceIcon = deviceTypeIcons.get(typeKey) ?? Box
                    return <tr key={device.device_id}>
                      <td><span className="device-id">{device.device_id}</span></td>
                      <td className="device-name">{device.name}</td>
                      <td>
                        <span className={`type-label type-label--${deviceTypeIcons.has(typeKey) ? typeKey : 'other'}`}>
                          <DeviceIcon size={16} aria-hidden="true" />
                          {device.device_type}
                        </span>
                      </td>
                      <td><span className="ip-address">{device.ip_address}</span></td>
                      <td>
                        <span className={`status-label status-label--${device.status}`} aria-busy={updatingDevices.has(device.device_id)}>
                          <span className="status-dot" aria-hidden="true" />
                          {isAdmin ? <select
                            className="status-select"
                            aria-label={`Status for ${device.name} (${device.device_id})`}
                            disabled={updatingDevices.has(device.device_id)}
                            value={device.status}
                            onChange={(event) => void handleStatusChange(device, event.target.value as DeviceStatus)}
                          >
                            <option value="online">Online</option>
                            <option value="offline">Offline</option>
                          </select> : <span>{device.status}</span>}
                          {updatingDevices.has(device.device_id) && <span role="status">Saving...</span>}
                        </span>
                      </td>
                    </tr>
                  })}
                </tbody>
              </table>
            </div>
          )}

          <nav className="pagination" aria-label="Device pages">
            <button
              className="pagination-button"
              type="button"
              onClick={() => setPage((current) => Math.max(0, current - 1))}
              disabled={page === 0 || loadState !== 'success'}
            >
              <ChevronLeft size={16} aria-hidden="true" /> Previous
            </button>
            <span className="page-indicator" aria-live="polite">Page {page + 1}</span>
            <button
              className="pagination-button"
              type="button"
              onClick={() => setPage((current) => current + 1)}
              disabled={!hasNextPage || loadState !== 'success'}
            >
              Next <ChevronRight size={16} aria-hidden="true" />
            </button>
          </nav>
        </section>

        <footer className="dashboard-footer">
          <span>NetPulse network operations</span>
          <span>Device records supplied by FastAPI</span>
        </footer>
      </main>

      {isAdmin && isFormOpen && (
        <div
          className="dialog-backdrop"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) closeRegistrationForm()
          }}
        >
          <section
            className="device-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="device-form-title"
            onKeyDown={(event) => {
              if (event.key === 'Escape') closeRegistrationForm()
            }}
          >
            <div className="dialog-heading">
              <div>
                <p className="eyebrow">Fleet records</p>
                <h2 id="device-form-title">Add device</h2>
              </div>
              <button
                className="dialog-close"
                type="button"
                onClick={closeRegistrationForm}
                aria-label="Close registration form"
                disabled={submitState === 'submitting'}
              >
                <X size={19} aria-hidden="true" />
              </button>
            </div>
            <p className="dialog-description">
              Enter the device details to add it to the live inventory.
            </p>

            <form className="device-form" onSubmit={handleRegistration}>
              <fieldset disabled={submitState === 'submitting'}>
                <label className="form-field">
                  <span>Device ID <span className="optional-label">Optional</span></span>
                  <input
                    autoComplete="off"
                    maxLength={64}
                    name="device_id"
                    onChange={(event) => updateFormValue('device_id', event.target.value)}
                    placeholder="Leave blank to generate an ID"
                    value={formValues.device_id ?? ''}
                  />
                </label>

                <label className="form-field">
                  <span>Name <span className="required-marker">Required</span></span>
                  <input
                    autoComplete="off"
                    maxLength={100}
                    name="name"
                    onChange={(event) => updateFormValue('name', event.target.value)}
                    placeholder="e.g. Branch Router"
                    required
                    value={formValues.name}
                  />
                </label>

                <label className="form-field">
                  <span>Device type <span className="required-marker">Required</span></span>
                  <input
                    name="device_type"
                    autoComplete="off"
                    list="existing-device-types"
                    maxLength={16}
                    onChange={(event) => updateFormValue('device_type', event.target.value)}
                    placeholder="e.g. firewall"
                    required
                    value={formValues.device_type}
                  />
                  <datalist id="existing-device-types">
                    {deviceTypes.map((deviceType) => (
                      <option key={deviceType} value={deviceType} />
                    ))}
                  </datalist>
                </label>

                <label className="form-field">
                  <span>IP address <span className="required-marker">Required</span></span>
                  <input
                    autoComplete="off"
                    inputMode="decimal"
                    name="ip_address"
                    onChange={(event) => updateFormValue('ip_address', event.target.value)}
                    placeholder="192.168.10.1"
                    required
                    value={formValues.ip_address}
                  />
                </label>

                <label className="form-field">
                  <span>Initial status</span>
                  <select
                    name="status"
                    onChange={(event) => updateFormValue('status', event.target.value as DeviceStatus)}
                    value={formValues.status}
                  >
                    <option value="online">Online</option>
                    <option value="offline">Offline</option>
                  </select>
                </label>
              </fieldset>

              {formError && <p className="form-error" role="alert">{formError}</p>}

              <div className="form-actions">
                <button
                  className="cancel-button"
                  type="button"
                  onClick={closeRegistrationForm}
                  disabled={submitState === 'submitting'}
                >
                  Cancel
                </button>
                <button
                  className="add-device-button"
                  type="submit"
                  disabled={submitState === 'submitting'}
                >
                  {submitState === 'submitting' ? 'Registering…' : 'Register device'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
    </div>
  )
}

function App() {
  const { session, logout } = useAuth()
  return session ? <Dashboard session={session} logout={logout} /> : <LoginPage />
}

export default App

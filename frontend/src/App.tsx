import { useEffect, useState, type FormEvent } from 'react'
import './App.css'
import {
  createDevice,
  fetchDevices,
  isDeviceList,
  isDeviceResponse,
} from './services/deviceApi'
import type {
  Device,
  DeviceCreatePayload,
  DeviceFilters,
  DeviceStatus,
  DeviceType,
} from './services/deviceApi'

type LoadState = 'loading' | 'success' | 'error'
type SubmitState = 'idle' | 'submitting'

const emptyDeviceForm: DeviceCreatePayload = {
  name: '',
  device_type: 'router',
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

function App() {
  const [allDevices, setAllDevices] = useState<Device[]>([])
  const [devices, setDevices] = useState<Device[]>([])
  const [loadState, setLoadState] = useState<LoadState>('loading')
  const [errorMessage, setErrorMessage] = useState('')
  const [hasLoadedInventory, setHasLoadedInventory] = useState(false)
  const [searchTerm, setSearchTerm] = useState('')
  const [selectedStatus, setSelectedStatus] = useState<'all' | DeviceStatus>('all')
  const [selectedType, setSelectedType] = useState<'all' | DeviceType>('all')
  const [refreshKey, setRefreshKey] = useState(0)
  const [isFormOpen, setIsFormOpen] = useState(false)
  const [formValues, setFormValues] = useState<DeviceCreatePayload>(emptyDeviceForm)
  const [submitState, setSubmitState] = useState<SubmitState>('idle')
  const [formError, setFormError] = useState('')
  const [successMessage, setSuccessMessage] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    const filters: DeviceFilters = {
      ...(searchTerm.trim() ? { search: searchTerm.trim() } : {}),
      ...(selectedStatus !== 'all' ? { status: selectedStatus } : {}),
      ...(selectedType !== 'all' ? { device_type: selectedType } : {}),
    }
    const hasFilters = Object.keys(filters).length > 0

    async function loadDevices() {
      setLoadState('loading')
      try {
        const allPromise = fetchDevices({}, controller.signal)
        const visiblePromise = hasFilters
          ? fetchDevices(filters, controller.signal)
          : allPromise
        const [allPayload, visiblePayload] = await Promise.all([
          allPromise,
          visiblePromise,
        ])

        if (!isDeviceList(allPayload) || !isDeviceList(visiblePayload)) {
          throw new Error('The devices response has an unexpected format.')
        }

        setAllDevices(allPayload)
        setDevices(visiblePayload)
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
  }, [searchTerm, selectedStatus, selectedType, refreshKey])

  const onlineCount = allDevices.filter((device) => device.status === 'online').length
  const offlineCount = allDevices.length - onlineCount

  const hasFilters = Boolean(
    searchTerm.trim() || selectedStatus !== 'all' || selectedType !== 'all',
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
    setSelectedType('all')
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

    const optionalDeviceId = formValues.device_id?.trim()
    const payload: DeviceCreatePayload = {
      name: normalizedName,
      device_type: formValues.device_type,
      ip_address: normalizedIp,
      status: formValues.status,
      ...(optionalDeviceId ? { device_id: optionalDeviceId } : {}),
    }

    setSubmitState('submitting')
    setFormError('')
    try {
      const created = await createDevice(payload)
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
          <span className="brand-mark" aria-hidden="true">N</span>
          <span className="brand-name">NetPulse</span>
          <span className="brand-section">OPERATIONS</span>
        </a>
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
              <span className="summary-index" aria-hidden="true">01</span>
            </div>
            <strong className="summary-value" aria-live="polite">
              {hasLoadedInventory ? allDevices.length : '--'}
            </strong>
            <span className="summary-caption">Registered in NetPulse</span>
          </article>

          <article className="summary-card summary-card--online">
            <div className="summary-topline">
              <span className="summary-label">Online devices</span>
              <span className="summary-index" aria-hidden="true">02</span>
            </div>
            <strong className="summary-value" aria-live="polite">
              {hasLoadedInventory ? onlineCount : '--'}
            </strong>
            <span className="summary-caption">Reporting online</span>
          </article>

          <article className="summary-card summary-card--offline">
            <div className="summary-topline">
              <span className="summary-label">Offline devices</span>
              <span className="summary-index" aria-hidden="true">03</span>
            </div>
            <strong className="summary-value" aria-live="polite">
              {hasLoadedInventory ? offlineCount : '--'}
            </strong>
            <span className="summary-caption">Requiring attention</span>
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
              <button
                className="add-device-button"
                type="button"
                onClick={openRegistrationForm}
              >
                Add Device
              </button>
            </div>
          </div>

          <div className="inventory-controls">
            <label className="search-field">
              <span className="visually-hidden">Search devices by name, ID, or IP address</span>
              <span className="search-icon" aria-hidden="true">⌕</span>
              <input
                type="search"
                aria-label="Search devices by name, ID, or IP address"
                placeholder="Search name, device ID, or IP"
                value={searchTerm}
                onChange={(event) => setSearchTerm(event.target.value)}
              />
            </label>
            <label className="filter-field">
              <span>Status</span>
              <select
                value={selectedStatus}
                onChange={(event) => setSelectedStatus(event.target.value as 'all' | DeviceStatus)}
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
                onChange={(event) => setSelectedType(event.target.value as 'all' | DeviceType)}
              >
                <option value="all">All types</option>
                <option value="router">Router</option>
                <option value="switch">Switch</option>
                <option value="server">Server</option>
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
                  {devices.map((device) => (
                    <tr key={device.device_id}>
                      <td><span className="device-id">{device.device_id}</span></td>
                      <td className="device-name">{device.name}</td>
                      <td>
                        <span className={`type-label type-label--${device.device_type}`}>
                          {device.device_type}
                        </span>
                      </td>
                      <td><span className="ip-address">{device.ip_address}</span></td>
                      <td>
                        <span className={`status-label status-label--${device.status}`}>
                          <span className="status-dot" aria-hidden="true" />
                          {device.status}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <footer className="dashboard-footer">
          <span>NetPulse network operations</span>
          <span>Device records supplied by FastAPI</span>
        </footer>
      </main>

      {isFormOpen && (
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
                ×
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
                  <select
                    name="device_type"
                    onChange={(event) => updateFormValue('device_type', event.target.value as DeviceType)}
                    required
                    value={formValues.device_type}
                  >
                    <option value="router">Router</option>
                    <option value="switch">Switch</option>
                    <option value="server">Server</option>
                  </select>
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

export default App

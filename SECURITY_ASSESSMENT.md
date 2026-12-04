# NetPulse Security Assessment

Assessment scope: the existing FastAPI, SQLAlchemy/SQLite, and React code reviewed through Hands-on 7, including JWT authentication. This assessment records observable controls; it is not a penetration test or a claim that every deployment configuration was audited.

| Area | Classification | Evidence and scope |
| --- | --- | --- |
| Authentication | **Implemented; operational setup required** | `POST /auth/login` verifies Argon2 hashes and issues 30-minute HS256 JWTs with required `sub`, `iat`, and `exp` claims. Protected requests validate signature/claims and look up the active user on every request. Unknown users receive dummy-hash verification; malformed stored hashes fail safely. No user is seeded or provisioned, so login remains unavailable until an administrator is created through a trusted out-of-band process. |
| Authorization | **Implemented for current route matrix** | Authenticated users can read device, alert, and analytics data. Only `admin` users can register devices or change device status. The role is re-read from SQLite on each request; inactive/deleted users are rejected. The `viewer` and `admin` roles do not yet define finer-grained permissions beyond these route rules. |
| Input validation | **Already protected** | Pydantic request models constrain device and login fields, reject extra fields, and validate allowed status/role values. Login errors use a generic response; password values are redacted from 422 validation details. Device names and IDs have service/database uniqueness checks. |
| SQL queries | **Already protected in reviewed paths** | Device, alert, and user lookups use SQLAlchemy expressions and bound values. The name migration's direct SQL is static and has no user-derived SQL fragments. No string-interpolated query input was found in the reviewed application paths. |
| XSS | **Already protected in reviewed UI** | React renders device and alert values through JSX text nodes, which are escaped by React. No `dangerouslySetInnerHTML` or equivalent raw HTML sink was found in `frontend/src`. This does not assess future components or third-party scripts. |
| Error handling | **Already protected for auth/data routes; requires deployment review** | Invalid credentials/tokens return generic 401 with `WWW-Authenticate: Bearer`; insufficient role returns 403; validation returns 422 with password inputs masked. Expected device errors map to 404/409. Confirm production debug/error settings and generic 500 responses in deployment. |
| Secrets | **Local safeguard implemented; deployment configuration required** | `JWT_SECRET_KEY` is loaded from ignored `.env`; if absent, the process generates a cryptographically random ephemeral key and warns. Tokens are invalidated on restart unless a stable secret is configured. `.env.example` contains placeholders only. Use a protected secret store and deliberate rotation policy in deployment. |
| Logging | **Already protected with limits** | Structured logs include request IDs and redact top-level fields named password, token, API key, authorization, or secret. Login code does not log submitted credentials or request bodies. The redactor is a last-resort safeguard and does not recursively inspect nested values. |
| CORS | **Restricted for configured local frontend origins** | CORS allows only origins in `CORS_ORIGINS` (default local Vite origins), GET/POST/PATCH/OPTIONS, and Authorization/Content-Type/X-Request-ID headers. Configure the exact production frontend origin; do not use a wildcard with credentials. |
| Security headers | **Implemented** | Responses add `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: strict-origin-when-cross-origin`. |

## User Model Change

The `users` table has a unique indexed username, a `hashed_password` field, a database check restricting roles to `admin` or `viewer`, an active flag, and a UTC creation-time default. `LoginRequest` uses `SecretStr`; `UserResponse` deliberately has no password-hash field. Passwords are one-way Argon2 hashes; JWT signing uses a separate HMAC secret to protect token integrity. JWT payloads are signed, not encrypted, and do not contain passwords.

The app's existing `Base.metadata.create_all()` adds the missing table without replacing the existing SQLite database. Tests use isolated temporary databases to verify schema creation, username uniqueness, role constraints, UTC defaults, auth decisions, route permissions, CORS, headers, and safe responses. As of 2026-12-04 the local `users` table is empty; no default or demo users are created. Create the first admin only through a trusted local provisioning procedure before using login.

## Browser Session

The React login flow keeps the token and profile in memory, does not persist them in local or session storage, and unmounts dashboard state and aborts session requests on logout or a protected-request 401. Reloading the browser starts a new session and requires login. Viewers do not see device write controls; server-side authorization remains authoritative, and a 403 is displayed without logging out. The API client restricts bearer requests to same-origin proxied backend paths and rejects redirects. Memory-only storage limits persistence but does not prevent token theft by malicious JavaScript executing in the page; deployment security and XSS defenses remain important.

## Demo User Provisioning

`python -m scripts.seed_users` reads distinct 12-128 character demo passwords from the ignored local `.env`, hashes them with the existing Argon2 helper, and inserts missing `demo_admin` and `demo_viewer` accounts. Existing accounts are skipped without changing passwords, roles, or active status. No password or hash is printed. Isolated tests cover seed idempotency, preservation of existing rows, both login/profile roles, viewer write denial, and admin writes. The real local database was not seeded during the implementation because `.env` had not been configured; real browser logins and screenshots for both roles remain pending local provisioning.

The local development setup uses HTTP. MFA, refresh tokens, server-side token revocation, password reset, and production login rate limiting are not implemented. Review TLS, secret storage, browser/XSS exposure, account provisioning, and deployment settings before production use.

## Baseline

Before authentication changes: `python -m pytest -q` reported 122 passing tests and one pre-existing Starlette/httpx deprecation warning; `npm run build` completed successfully. After authentication changes: `python -m pytest -q` reported 131 passing tests with the same warning, and `npm run build` completed successfully. These are project test/build results, not security certification.
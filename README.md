# CivicAssist AI

Development foundation for an independent civic grievance platform for Bengaluru. Citizens can register, sign in, submit complaints, and view their saved reports and current status. Government integrations and advanced grievance workflows are not implemented yet.

## Included

- Separate Next.js/TypeScript/Tailwind frontend and Python 3.12/FastAPI backend.
- Requested frontend/backend libraries, recorded in npm and uv lockfiles.
- PostgreSQL/PostGIS, Redis, Qdrant, and a Celery worker through Docker Compose.
- Environment examples, API health check, and basic CI checks.
- SQLAlchemy models and Alembic migrations for roles, users, departments, and department operators.
- Citizen registration, password login, and a protected current-user API.

## Run with Docker

Install Docker Desktop with Linux containers, then run from the repository root:

```powershell
Copy-Item .env.example .env
docker run --rm python:3.12-slim-bookworm python -c "import secrets; print('JWT_SECRET=' + secrets.token_urlsafe(48))" | Add-Content .env
docker compose up --build -d --wait --wait-timeout 300
```

Frontend: <http://localhost:3000>. API docs: <http://localhost:8000/docs>. Process health: <http://localhost:8000/api/v1/health>.

Compose runs database migrations before starting the API. Only the three role names are seeded; no accounts, departments, or government responsibility mappings are seeded. The API requires a unique `JWT_SECRET` of at least 32 characters and rejects startup without it.

```powershell
docker compose exec -T backend python -c "from app.workers.celery_app import ping; assert ping.delay().get(timeout=30) == 'pong'"
docker compose down
```

`down` preserves database volumes. Ports bind to localhost. The example credentials and Compose configuration are for local development only. `NEXT_PUBLIC_API_URL` is embedded at frontend build time; rebuild when changing it.

If port 8000 is occupied, set `BACKEND_PORT=8010` and `NEXT_PUBLIC_API_URL=http://localhost:8010` in `.env` before building.
If port 3000 is occupied, set `FRONTEND_PORT=3010` and `FRONTEND_URL=http://localhost:3010`.

## Native development

Prerequisites: Node.js 24 LTS, npm, and [uv](https://docs.astral.sh/uv/getting-started/installation/). uv installs the required Python 3.12 without replacing global Python.

```powershell
docker compose up -d postgres redis qdrant
cd frontend
Copy-Item .env.example .env.local
npm ci
npm run dev
```

In a second terminal from the repository root:

```powershell
cd backend
uv sync --locked --extra ml
uv run --extra ml alembic upgrade head
uv run --extra ml uvicorn app.main:app --reload
```

The `ml` extra installs Sentence Transformers and faster-whisper. Model weights are not downloaded during setup. Use `uv sync --locked` for a lightweight API environment. OCR's Tesseract executable with English, Hindi, and Kannada data is included in Docker; native OCR development needs a separate Tesseract installation. No API key is required to run this setup.

For a native Windows worker, run `uv run celery -A app.workers.celery_app:celery_app worker --pool=solo --loglevel=info`. Docker uses Linux workers. Native worker environment variables must be exported in the shell; Compose provides them automatically.

## Checks

```powershell
cd frontend
npm run typecheck
npm test
npm run build
cd ../backend
uv run ruff check .
uv run pytest
cd ..
docker compose config --quiet
```

For native development, copy the root `.env.example` to `.env` and generate `JWT_SECRET` before starting the API. From the root, use `uv run --project backend python -c "import secrets; print('JWT_SECRET=' + secrets.token_urlsafe(48))" | Add-Content .env`. Configuration reads that file; shell variables take precedence. Commit successful writes explicitly when using the session dependency; unfinished transactions roll back when the session closes.

To create a schema migration: `uv run alembic revision --autogenerate -m "describe change"`. Review generated SQL before applying it. To roll back this initial schema on a disposable database: `uv run alembic downgrade base` (deletes the identity/department tables, retains PostGIS).

Autogeneration only inspects mapped application tables, leaving extension-owned and unrelated tables alone. Removing a table requires an explicit reviewed `op.drop_table` migration.

PostgreSQL integration tests run automatically in CI. To run locally from `backend/`:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://civicassist:civicassist_local@localhost:5432/civicassist"
uv run pytest
```

Tests create a random schema inside a transaction and roll it back. Without `TEST_DATABASE_URL`, database and authentication integration tests are skipped. Tests cover migrations, constraints, registration, password hashing, login, and rejected credentials/tokens. Never commit real credentials.

## Authentication API

- `POST /api/v1/auth/register`: JSON `email`, `password`, `full_name`. Passwords must contain 12–128 characters. Emails are trimmed and lowercased. Registration always creates a citizen; role fields and other extra fields are rejected. Returns public user fields, or HTTP 409 for an existing email.
- `POST /api/v1/auth/login`: JSON `email`, `password`. Returns `access_token`, `refresh_token`, `token_type: bearer`, and `expires_in: 900`. Invalid credentials return the same HTTP 401 response for unknown users and incorrect passwords.
- `POST /api/v1/auth/refresh`: JSON `refresh_token`. Returns a new token pair and consumes the supplied refresh token. Sessions have an absolute seven-day lifetime from login. Only SHA-256 hashes of randomly generated refresh tokens are stored in the database. Reusing a consumed token revokes that entire login session, including its current access token; clients must serialize refresh requests and replace the saved refresh token after every successful rotation.
- `POST /api/v1/auth/logout`: JSON `refresh_token` from that login (current or previously rotated). Revokes that session immediately and returns HTTP 204, including for unknown/already logged-out tokens. Other login sessions stay active. An unexpired access token is not required for refresh or logout.
- `GET /api/v1/auth/me`: send `Authorization: Bearer <access_token>`. Returns the current database user and role; invalid/expired tokens and deleted users return HTTP 401.

Use the API docs to register and log in, then paste the token into **Authorize** to try `/auth/me`. Passwords are stored using Argon2id. JWT validation fixes the signing algorithm, issuer, audience, expiry, and token type. Token responses disable caching and never return password hashes.

Access tokens expire after 15 minutes and are checked against their database session on protected requests, so logout and refresh-token replay revoke access immediately. Tokens issued before this session migration lack the required session ID; log in again after upgrading. Apply `uv run alembic upgrade head` for native development; Compose runs the migration automatically. Downgrading this migration deletes login sessions and refresh-token history.

Email verification, password reset, login throttling, and persistent browser token storage remain separate follow-ups. Refresh tokens are credentials: keep them private and out of URLs/logs. Local HTTP is for development; deployed authentication requires HTTPS.

## Browser authentication

Open `/register` to create a citizen account, then `/login` to sign in. `/account` verifies the current user through the API and provides logout and a link to report an issue. Forms validate inputs, prevent duplicate submissions, and show account-conflict, credential, and connection errors.

This minimal frontend stores tokens only in memory. Navigation through its links preserves the session; reloading or closing the page requires signing in again. It does not write tokens to localStorage, sessionStorage, cookies, or URLs. Expired access checks share one refresh request and save the rotated token. A failed server logout retains the session for retry. Persistent browser sessions remain a separate follow-up.

`NEXT_PUBLIC_API_URL` must be reachable from the browser, and the backend's `FRONTEND_URL` must match the frontend origin. These values are already configured by Compose. Run `npm test` in `frontend/` for the auth-client tests; CI runs them alongside typechecking and the build.

## Basic complaint submission

From `/account`, choose **Report a civic issue** to open `/complaints/new`. Enter a title (5–160 characters), description (10–5000), category, and street/landmark (5–500). The receipt shows the saved UUID complaint ID, submission time, and `submitted` status, with a link to track the saved report. Submissions remain inside CivicAssist and are not delivered to a government department.

`POST /api/v1/complaints` requires a valid bearer token for a citizen. JSON fields: `title`, `description`, `category`, `location`, and UUID `submission_id`. Categories are `roads`, `garbage`, `water_supply`, `drainage`, `streetlights`, `public_infrastructure`, `sanitation`, and `other`. The server sets ownership and status; client-supplied owner/status fields are rejected. Descriptions and locations are private; no public read/list endpoint is exposed.

Each browser draft has a retry key. Retrying the same unchanged submission returns its original receipt (HTTP 200), while a new submission returns HTTP 201. Reusing a key with different data returns HTTP 409. The key is scoped to the signed-in citizen. Form data stays visible after transient errors and is not written to browser storage.

Apply migration `0003_complaints` with `uv run alembic upgrade head`, or rebuild with Compose. Downgrading this migration deletes complaint records. Uploads, geographic coordinates/maps, AI processing, and notifications remain separate increments.

## Citizen listing and tracking

Choose **View my complaints** from `/account` to open `/complaints`. Reports appear newest first, with 20 per page. Each links to `/complaints/{id}`, which shows the saved title, ID, category, description, location, submission time, and current status. Empty, loading, not-found, and connection-error states are shown explicitly. Use **Refresh** to fetch the current database record again.

- `GET /api/v1/complaints?limit=20&offset=0`: citizen-only list, always scoped to the authenticated owner. Returns `items`, `total`, `limit`, and `offset`; summaries exclude descriptions/locations. Limits are 1–50 and offsets 0–100000, ordered by submission time then ID descending.
- `GET /api/v1/complaints/{id}`: citizen-only saved report. Another owner's ID and an unknown ID both return the same HTTP 404 response. Unauthenticated/revoked sessions return HTTP 401; administrative/operator accounts return HTTP 403 on these citizen endpoints.

These are private authenticated views, with `Cache-Control: no-store`; they are not public tracking links. Browser sessions still require signing in after a full page reload. Complaint details also include chronological status history and citizen-visible notes. Resolution evidence remains a later increment.

## Basic administrator status updates

An existing `administrator` account gets **Manage complaints** on `/account`. `/admin/complaints` shows all reports with pagination; opening a report shows its details, history, and permitted next statuses. A note (1–1000 characters) is required and visible to the submitting citizen. Refresh the citizen's tracking page to see an update.

- `GET /api/v1/admin/complaints` and `GET /api/v1/admin/complaints/{id}` require an administrator role checked against the database. Detail responses include `allowed_statuses`.
- `PATCH /api/v1/admin/complaints/{id}/status`: JSON `expected_status`, `status`, and `note`. Supported transitions are `submitted → acknowledged → in_progress → resolved → closed`; resolved reports can return to `in_progress`. Closed reports cannot change. A mismatched current status or disallowed transition returns HTTP 409.

Status changes and history entries commit together under a row lock. History records the actor internally, while responses expose only the transition, note, and timestamp. Entries cannot be edited or individually deleted; deleting their parent complaint permits cascade cleanup. Migration `0004_status_history` backfills original submissions and refuses downgrade while a complaint has progressed beyond `submitted`.

Administrator access is app-wide in this increment. Only grant it through trusted database administration to an existing account by setting `users.role_name` to `administrator`; registration always creates citizens. There is no public role-management endpoint. Jurisdiction scoping, attachments, and notifications are not included. No new dependencies are required.

## Basic department assignment

On an administrator's complaint detail page, choose an active department and select **Save department assignment**. Choose **Unassigned** to clear it. Citizens see the department's name and city on their private tracking page. Assignment does not change complaint status or deliver a report outside CivicAssist.

- `GET /api/v1/admin/departments`: administrator-only active departments, sorted by city and name.
- `PATCH /api/v1/admin/complaints/{id}/department`: administrator-only JSON `department_id` (UUID or `null`) and required `expected_department_id` (the current UUID or `null`). Unknown/inactive departments return HTTP 422; a mismatched assignment or closed complaint returns HTTP 409. Updates lock the complaint row. Assign, reassign, and clear all use the same endpoint.

Departments use the existing `departments` table and can be created through **Manage departments** on an administrator's account page. No departments or government mappings are seeded. An empty table shows **No active departments are available**. Deactivated departments remain visible on existing assignments but cannot receive new assignments. Referenced departments cannot be deleted; deactivate them instead.

Migration `0005_department` adds a nullable department reference and leaves existing complaints unassigned. Compose applies it automatically; native development uses `uv run alembic upgrade head`. Downgrading removes the assignment column and its values. This increment stores the current assignment only; assignment history, automatic routing, and notifications remain separate work. No new dependencies are needed.

## Department operator complaints

A signed-in `department_operator` account gets **View department complaints** on `/account`. `/operator/complaints` lists reports assigned to any active department linked to that user in `department_operators`, with 20 reports per page. The detail page shows the report, current department, and status history, and reuses the status form with a required citizen-visible note. Operators cannot change department assignments or access the administrator queue.

- `GET /api/v1/operator/complaints?limit=20&offset=0`: scoped list and total; limits 1–50, offsets 0–100000, newest first with ID as tie-breaker. Users with no active memberships receive an empty list.
- `GET /api/v1/operator/complaints/{id}`: scoped detail and permitted next statuses. Another department's report, inactive department, unassigned report, and unknown ID all return the same HTTP 404 response.
- `PATCH /api/v1/operator/complaints/{id}/status`: the existing `expected_status`, `status`, and `note` payload and lifecycle. It rechecks the current assignment after locking the complaint, then holds shared membership/department locks until the status and actor-attributed history entry commit. Reassignment, membership removal, or department deactivation removes access; stale status changes return HTTP 409. Citizens see saved updates on their tracking page.

All three endpoints require the current database operator role and return `Cache-Control: no-store` on successful responses. Administrators can configure operator memberships through **Manage department operators** on `/account`. There are no new dependencies or schema migrations. Notifications and geographic jurisdiction rules remain separate work.

## Basic admin department management

Administrators can open **Manage departments** from `/account` or the assignment form to visit `/admin/departments`. The page lists active and inactive departments, creates a department, and edits its name, city, and **Active** checkbox. Text is trimmed; names require 1–160 characters and cities 1–100. Blank fields and duplicate name/city pairs are rejected. The existing database uniqueness check is case-sensitive.

- `GET /api/v1/admin/departments?include_inactive=true`: include inactive departments. The default still returns active departments for complaint assignment. Both responses now include `is_active`.
- `POST /api/v1/admin/departments`: JSON `name`, `city`, and optional boolean `is_active` (defaults to `true`). Returns the saved department with HTTP 201, or HTTP 409 for an existing name/city pair.
- `PATCH /api/v1/admin/departments/{id}`: JSON `name`, `city`, `is_active`, and `expected` containing the original `name`, `city`, and `is_active`. The server locks the department and compares the original values; stale edits or duplicate names in the same city return HTTP 409. Unknown IDs return HTTP 404. Extra fields are rejected.

Deactivation keeps assignments and operator memberships intact but blocks new assignment and operator access for that department. Reactivation restores access for its existing operators. There is no department-delete endpoint. These routes require the current administrator role; successful responses disable caching. This increment adds no schema migrations, dependencies, or public role grants.

## Basic admin department operator management

Administrators can open **Manage department operators** from `/account` to visit `/admin/operators`. Choose a department to list its memberships (20 per page), add an existing registered account by email, or remove a membership. Inactive departments remain available for reviewing/removing memberships, but cannot receive new operators.

- `GET /api/v1/admin/departments/{id}/operators?limit=20&offset=0`: membership list and total, ordered by email then user ID. Limits are 1–50 and offsets 0–100000. Only ID, name, email, and role are returned; account credentials are excluded.
- `POST /api/v1/admin/departments/{id}/operators`: JSON `email`, trimmed and matched case-insensitively against registered accounts. Creates a membership with HTTP 201; an existing membership returns HTTP 200 without duplication. A citizen with no memberships becomes a department operator. Existing operators can belong to multiple departments. Administrator accounts cannot be converted. Missing accounts/departments return HTTP 404; inactive departments or protected/conflicting roles return HTTP 409. Extra fields are rejected.
- `DELETE /api/v1/admin/departments/{id}/operators/{user_id}`: removes that membership, returning HTTP 204, including repeated removal. Removing the last membership returns an operator to the citizen role; other memberships keep their operator role. Accounts, complaints, and status history are retained. Unknown accounts/departments return HTTP 404.

The role change takes effect on the next protected request, including existing login sessions. Operators can access complaints assigned to their active departments and cannot use citizen reporting until their last membership is removed. The form explains these effects before submission. Role and membership changes commit together and serialize per account. Legacy citizen accounts with existing membership rows must have those rows reviewed/removed before promotion, so adding one department cannot silently activate other access.

These are administrator-only routes with caching disabled on successful responses. This feature creates no accounts, passwords, or invitations, and cannot grant administrator privileges. No new dependencies or migrations are needed.

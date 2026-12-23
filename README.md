# CivicAssist AI

Independent civic grievance platform for Bengaluru with citizen reporting, department operations, geospatial views, private evidence, and a document-grounded assistant. Government delivery is not connected.

## Included

- Citizen registration, rotating refresh tokens, logout, profile, complaint submission and tracking.
- Six complaint states, reviewed priority/category, department assignment, operator membership management, private remarks and information requests.
- Private complaint/resolution photographs, metadata removal, local or S3-compatible storage, notifications and post-resolution feedback.
- PostGIS nearby search, approximate shared markers, clustering, map/list views, date/category/status filters and concentration overlays.
- Scoped activity, monthly/category trends, department counts and measured first-resolution times; append-only administrative audit.
- English/Hindi/Kannada local Whisper transcription with a reviewable transcript.
- Authentic government-source ingestion, PDF extraction/OCR, semantic section grouping, version/checksum tracking and retryable Celery jobs.
- BGE-M3 dense search, BM25, multi-query RRF, BGE reranking, bounded evidence and verified citation IDs. Optional Gemini query rewriting, grounded generation, draft classification and image observations.
- Private assistant conversations, source provenance, saved retrieval comparisons and exported results using reviewed gold chunk IDs.
- Locked dependencies, Docker Compose, CI, database integration tests and desktop/mobile browser workflow checks.

## Run with Docker

Install Docker Desktop with Linux containers, then run from the repository root:

```powershell
Copy-Item .env.example .env
docker run --rm python:3.12-slim-bookworm python -c "import secrets; print('JWT_SECRET=' + secrets.token_urlsafe(48))" | Add-Content .env
docker compose up --build -d --wait --wait-timeout 300
```

Frontend: <http://localhost:3000>. API docs: <http://localhost:8000/docs>. Process health: <http://localhost:8000/api/v1/health>. Readiness: <http://localhost:8000/api/v1/ready> checks the migrated database and Redis. Compose also probes the frontend and worker. Change host ports with `POSTGRES_PORT`, `REDIS_PORT`, `QDRANT_PORT`, `BACKEND_PORT` or `FRONTEND_PORT`. Update the matching host URLs in `.env` and rebuild the frontend when its public API URL changes. Internal service ports stay fixed.

Compose runs database migrations before starting the API. Only the three role names are seeded; no accounts, departments, or government responsibility mappings are seeded. The API requires a unique `JWT_SECRET` of at least 32 characters and rejects startup without it.

```powershell
docker compose exec -T backend python -c "from app.workers.celery_app import ping; assert ping.delay().get(timeout=30) == 'pong'"
docker compose down
```

`down` preserves database volumes. Ports bind to localhost. The example credentials and Compose configuration are for local development only. `NEXT_PUBLIC_API_URL` is embedded at frontend build time; rebuild when changing it.

If port 8000 is occupied, set `BACKEND_PORT=8010` and `NEXT_PUBLIC_API_URL=http://localhost:8010` in `.env` before building.
If port 3000 is occupied, set `FRONTEND_PORT=3010` and `FRONTEND_URL=http://localhost:3010`.

## Optional local monitoring

With the Docker environment configured, start the API and monitoring services from the repository root.

```powershell
docker compose -f compose.yaml -f compose.monitoring.yaml up --build -d --wait backend prometheus grafana
```

Open [Grafana](http://localhost:3001) for scrape status, the 5xx error percentage, requests by status and p95 latency by route. [Prometheus](http://localhost:9090/targets) scrapes the single API process at `backend:9091/metrics` every 10 seconds. Allow two scrapes for rates to appear. Counts include readiness probes. Labels use route templates or `unmatched`.

[Prometheus alerts](http://localhost:9090/alerts) show pending and firing rules. [Alertmanager](http://localhost:9093) shows active alerts and supports silences. The local receiver sends no external notifications.

- **Critical** when Prometheus cannot scrape the API for 1 minute. Check the backend and its metrics listener.
- **Warning** when more than 5% of requests return 5xx for 2 minutes, using a rolling 5-minute window with at least 20 requests. Check readiness and the API logs.

All three UIs bind to localhost. Grafana allows read-only anonymous access. Keep them private. Override `GRAFANA_PORT`, `PROMETHEUS_PORT` or `ALERTMANAGER_PORT` in `.env` if needed. Use the same two Compose files with `down` to stop the stack.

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
uv run --extra ml uvicorn app.main:app --reload --no-access-log
```

The `ml` extra installs Sentence Transformers and faster-whisper. Model weights download on first use or through the explicit cache command below. Use `uv sync --locked` for a lightweight API environment. OCR's Tesseract executable with English, Hindi, and Kannada data is included in Docker; native OCR development needs a separate Tesseract installation. Gemini is optional: without a key the assistant returns source passages, and citizens can submit manually.

For a native Windows worker, run `uv run celery -A app.workers.celery_app:celery_app worker --pool=solo --loglevel=info`. Docker uses Linux workers. Export native worker environment variables in the shell; Compose supplies its service configuration automatically.

## API request tracing

Use the response's `X-Request-ID` to find its JSON access event in `docker compose logs --no-log-prefix backend`. The API accepts a hyphenated UUID from the caller or generates one. Handlers can read `request.state.request_id`. Each event includes a UTC timestamp, level, method, route template, status and duration in milliseconds. Unmatched and early rejected requests have a null route. Access events omit raw paths, query strings, bodies and credentials. Keep Uvicorn's duplicate access log disabled.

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

Email verification, password reset, and persistent browser token storage remain outside this version. Authentication requests are throttled through Redis. Refresh tokens are credentials: keep them private and out of URLs/logs. Local HTTP is for development; deployed authentication requires HTTPS.

## Browser authentication

Open `/register` to create a citizen account, then `/login` to sign in. `/account` verifies the current user through the API and provides logout and a link to report an issue. Forms validate inputs, prevent duplicate submissions, and show account-conflict, credential, and connection errors.

This minimal frontend stores tokens only in memory. Navigation through its links preserves the session; reloading or closing the page requires signing in again. It does not write tokens to localStorage, sessionStorage, cookies, or URLs. Expired access checks share one refresh request and save the rotated token. A failed server logout retains the session for retry. Persistent browser sessions remain a separate follow-up.

`NEXT_PUBLIC_API_URL` must be reachable from the browser, and the backend's `FRONTEND_URL` must match the frontend origin. These values are already configured by Compose. Run `npm test` in `frontend/` for the auth-client tests; CI runs them alongside typechecking and the build.

## Basic complaint submission

From `/account`, choose **Report a civic issue** to open `/complaints/new`. Enter a title (5–160 characters), description (10–5000), category, and street/landmark (5–500). The receipt shows the saved UUID complaint ID, submission time, and `submitted` status, with a link to track the saved report. Submissions remain inside CivicAssist and are not delivered to a government department.

`POST /api/v1/complaints` requires a valid bearer token for a citizen. JSON fields: `title`, `description`, `category`, `location`, and UUID `submission_id`. Categories are `roads`, `garbage`, `water_supply`, `drainage`, `streetlights`, `public_infrastructure`, `sanitation`, and `other`. The server sets ownership and status; client-supplied owner/status fields are rejected. Descriptions and locations are private; no public read/list endpoint is exposed.

Each browser draft has a retry key. Retrying the same unchanged submission returns its original receipt (HTTP 200), while a new submission returns HTTP 201. Reusing a key with different data returns HTTP 409. The key is scoped to the signed-in citizen. Form data stays visible after transient errors and is not written to browser storage.

Apply migration `0003_complaints` with `uv run alembic upgrade head`, or rebuild with Compose. Downgrading this migration deletes complaint records. The current workflow adds coordinates, private photographs, optional local voice transcription and optional provider suggestions. The browser requires an explicit location pin; older API clients may omit coordinates.

## Citizen listing and tracking

Choose **View my complaints** from `/account` to open `/complaints`. Reports appear newest first, with 20 per page. Each links to `/complaints/{id}`, which shows the saved title, ID, category, description, location, submission time, and current status. Empty, loading, not-found, and connection-error states are shown explicitly. Use **Refresh** to fetch the current database record again.

- `GET /api/v1/complaints?limit=20&offset=0`: citizen-only list, always scoped to the authenticated owner. Returns `items`, `total`, `limit`, and `offset`; summaries exclude descriptions/locations. Limits are 1–50 and offsets 0–100000, ordered by submission time then ID descending.
- `GET /api/v1/complaints/{id}`: citizen-only saved report. Another owner's ID and an unknown ID both return the same HTTP 404 response. Unauthenticated/revoked sessions return HTTP 401; administrative/operator accounts return HTTP 403 on these citizen endpoints.

These are private authenticated views, with `Cache-Control: no-store`; they are not public tracking links. Browser sessions still require signing in after a full page reload. Complaint details also include chronological status history and citizen-visible notes. Private resolution photographs and remarks are available on the tracking page.

## Basic administrator status updates

An existing `administrator` account gets **Manage complaints** on `/account`. `/admin/complaints` shows all reports with pagination; opening a report shows its details, history, and permitted next statuses. A note (1–1000 characters) is required and visible to the submitting citizen. Refresh the citizen's tracking page to see an update.

- `GET /api/v1/admin/complaints` and `GET /api/v1/admin/complaints/{id}` require an administrator role checked against the database. Detail responses include `allowed_statuses`.
- `PATCH /api/v1/admin/complaints/{id}/status`: JSON `expected_status`, `status`, and `note`. Supported transitions are `submitted → acknowledged → assigned → in_progress → resolved → closed`; resolved reports can return to `in_progress`. Closed reports cannot change. A mismatched current status or disallowed transition returns HTTP 409.

Status changes and history entries commit together under a row lock. History records the actor internally, while responses expose only the transition, note, and timestamp. Entries cannot be edited or individually deleted; deleting their parent complaint permits cascade cleanup. Migration `0004_status_history` backfills original submissions and refuses downgrade while a complaint has progressed beyond `submitted`.

Administrator access is app-wide in this increment. Only grant it through trusted database administration to an existing account by setting `users.role_name` to `administrator`; registration always creates citizens. There is no public role-management endpoint. This deployment uses an app-wide administrator and active department memberships for operators. Verified geographic jurisdiction data is not supplied; geographic routing is never asserted from invented boundaries.

## Basic department assignment

On an administrator's complaint detail page, choose an active department and select **Save department assignment**. Choose **Unassigned** to clear it. Citizens see the department's name and city on their private tracking page. Assigning an acknowledged complaint moves it to assigned; clearing an assigned complaint returns it to acknowledged. Submitted legacy reports retain their state on assignment. Assignments never deliver a report outside CivicAssist.

- `GET /api/v1/admin/departments`: administrator-only active departments, sorted by city and name.
- `PATCH /api/v1/admin/complaints/{id}/department`: administrator-only JSON `department_id` (UUID or `null`) and required `expected_department_id` (the current UUID or `null`). Unknown/inactive departments return HTTP 422; a mismatched assignment or closed complaint returns HTTP 409. Updates lock the complaint row. Assign, reassign, and clear all use the same endpoint.

Departments use the existing `departments` table and can be created through **Manage departments** on an administrator's account page. No departments or government mappings are seeded. An empty table shows **No active departments are available**. Deactivated departments remain visible on existing assignments but cannot receive new assignments. Referenced departments cannot be deleted; deactivate them instead.

Migration `0005_department` adds a nullable department reference and leaves existing complaints unassigned. Compose applies it automatically; native development uses `uv run alembic upgrade head`. Downgrading removes the assignment column and its values. Assignment changes are audited and notify the citizen. Suggested departments require retrieved evidence and human assignment; there is no automatic government delivery.

## Department operator complaints

A signed-in `department_operator` account gets **View department complaints** on `/account`. `/operator/complaints` lists reports assigned to any active department linked to that user in `department_operators`, with 20 reports per page. The detail page shows the report, current department, and status history, and reuses the status form with a required citizen-visible note. Operators cannot change department assignments or access the administrator queue.

- `GET /api/v1/operator/complaints?limit=20&offset=0`: scoped list and total; limits 1–50, offsets 0–100000, newest first with ID as tie-breaker. Users with no active memberships receive an empty list.
- `GET /api/v1/operator/complaints/{id}`: scoped detail and permitted next statuses. Another department's report, inactive department, unassigned report, and unknown ID all return the same HTTP 404 response.
- `PATCH /api/v1/operator/complaints/{id}/status`: the existing `expected_status`, `status`, and `note` payload and lifecycle. It rechecks the current assignment after locking the complaint, then holds shared membership/department locks until the status and actor-attributed history entry commit. Reassignment, membership removal, or department deactivation removes access; stale status changes return HTTP 409. Citizens see saved updates on their tracking page.

All three endpoints require the current database operator role and return `Cache-Control: no-store` on successful responses. Administrators can configure operator memberships through **Manage department operators** on `/account`. There are no new dependencies or schema migrations. Operators can upload resolution evidence and exchange citizen-visible remarks. Geographic jurisdiction boundaries are not inferred.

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

## Models and knowledge setup

Full Docker images include CPU inference libraries and OCR. Allow at least 12 GB for Docker and several GB of persistent model storage; first downloads can take several minutes. API and worker caches/evidence use named volumes. `docker compose down` preserves them; deleting volumes deletes saved data. Model weights are not committed or embedded in images.

From `backend/` after `uv sync --locked --extra ml`, run `uv run --extra ml python -m app.manage cache-models`. The embedding, reranking and speech defaults use pinned model revisions. In Docker: `docker compose exec backend python -m app.manage cache-models`.

On an empty installation, review [the catalog](backend/knowledge_sources.json), cache the models, then run `docker compose exec backend python -m app.manage initialize-catalog` before registering anyone. This optional command only imports bundled government sources. It cannot create users or grant privileges. It skips published or disabled sources and closes after the first signup. Initial CPU embedding can take tens of minutes.

Register the account you intend to administer, then explicitly provision the **first** administrator with `docker compose exec backend python -m app.manage bootstrap-admin --email YOUR_REGISTERED_EMAIL`. Bootstrap refuses once any administrator exists. This command is never run at startup. No demo users, passwords, departments or geographic responsibilities are seeded.

Use `/admin/knowledge` to register official HTTPS PDF/HTML URLs, publication/update dates and categories. Only `.gov.in` / `.nic.in` public hosts are accepted; redirects, private addresses and oversized downloads are rejected. Register the final official URL if a site redirects. OCR handles scanned PDF pages with English/Hindi/Kannada Tesseract data. Failed jobs retain the prior published version and can be retried. The same checksum skips indexing only when the current Qdrant vectors still exist; a missing vector index can be rebuilt. The explicit admin reindex action forces a new version, including after parser/chunker changes.

For an existing installation use `docker compose exec backend python -m app.manage import-sources --email YOUR_ADMIN_EMAIL`. This synchronous import records the administrator and returns an error if ingestion fails. Source availability and page layouts can change. Review publication dates and disable outdated material. The catalog covers three [Bengaluru property tax pages](https://bbmptax.karnataka.gov.in/Default.aspx), the [telecommunications order for the water board helpline](https://www.dot.gov.in/static/uploads/2026/04/86eff0d55a21f008033cd75e26c90351.pdf), [NITI Aayog’s governance report](https://www.niti.gov.in/node/2278), and three central grievance sources. [CPGRAMS guidance](https://pgportal.gov.in/Home/Faq) does not establish a municipal deadline.

### Department guidance

The citizen review screen offers category-specific guidance without sending a draft to a provider. [City references](backend/service_references.json) are displayed only when the normalized passage in the active report matches its reviewed SHA-256 digest. They describe general services. Verify the owner of a particular asset separately. No ward polygons or agency accounts are assumed.

To link a local department, copy the document ID from Knowledge. In **Evaluate retrieval and inspect passages**, inspect its current chunks and copy the ID of a passage that supports the city and service. In **Manage departments**, edit an active department, expand its responsibilities, and save the category, passage ID, and scope. Review actions are audited. Disabling the source hides its guidance. A new version requires a fresh review. Remove mappings before renaming a department or changing its city. A generated suggestion also requires a city match in the address and the specific reviewed passage among its citations. Staff still decide the assignment.

Gemini remains configurable. Set `GEMINI_API_KEY` privately and optionally `GEMINI_MODEL`; restart API/worker. The browser requires an explicit action before sending draft text/images, or an opt-in before generating an assistant answer. Retrieved passages work without Gemini. Provider errors and invalid citation IDs fail explicitly. Citation identity checking verifies references, not every factual claim: assess answer faithfulness on reviewed examples before public use. No live Gemini verification has been performed.

`PRIORITY_RULES_JSON` configures internal review suggestions (`review_after_hours`, `high_categories`). These do not overwrite administrator decisions or claim official deadlines. Reranking uses `RERANK_MIN_SCORE` (default 0.2); duplicate cosine threshold 0.72, same-category/30-day/300 m criteria are heuristics requiring corpus-specific calibration. Duplicate links require administrator confirmation and retain both original complaints.

## Evaluation and verification

At `/admin/evaluation`, load the civic benchmark or inspect current document chunks and enter reviewed questions and relevant IDs. The dashboard compares BM25, dense, hybrid and reranked retrieval with precision and recall at K, MRR, NDCG and context precision and recall. Runs save the labels, ranked IDs, versions and measurements. Failed modes have no scores. Recheck labels after source changes.

For a local read-only comparison across the catalog run the following after ingestion.

```powershell
docker compose exec backend python -m app.manage evaluate-smoke --benchmark civic --output .data/civic-eval.json
New-Item -ItemType Directory -Force ./backend/.data | Out-Null
docker compose cp backend:/app/.data/civic-eval.json ./backend/.data/civic-eval.json
```

The 17 questions target particular passages across eight sources, with English, Hindi and Kannada examples. A match uses all reviewed terms in the specified document. Other relevant passages may exist. This small set measures retrieval on those targets only. Omitting `--benchmark civic` uses the three-question PIB smoke check.

Local reference run over 323 passages from version 1 of all eight documents, with K = 3, BGE-M3 and a reranker cutoff of 0.2. It took about 15 minutes on CPU. Context recall uses the same relevant set and denominator as recall at K.

| Method | Precision@3 | Recall@3 | MRR | NDCG | Context precision |
| --- | ---: | ---: | ---: | ---: | ---: |
| BM25 | 0.2353 | 0.6765 | 0.6078 | 0.6103 | 0.2353 |
| Dense | 0.2549 | 0.7353 | 0.7059 | 0.6985 | 0.2549 |
| Hybrid | 0.2745 | 0.7941 | 0.7549 | 0.7497 | 0.2745 |
| Reranked | 0.2941 | 0.8235 | 0.7941 | 0.8018 | 0.5000 |

The reranked top three missed the target passages for a missing tax receipt, tax grievance lookup identifiers and a delayed CPGRAMS response. Keep direct links to the [municipal grievance form](https://bbmptax.karnataka.gov.in/Forms/grievancesreq.aspx), [tracking form](https://bbmptax.karnataka.gov.in/Forms/grievancestatus.aspx) and [CPGRAMS FAQ](https://pgportal.gov.in/Home/Faq) available for verification. Scores describe passage retrieval only.

For a human evaluation add a `review` object to a case. Include the de-identified `answer`, a `relevant` boolean, a `supported_claims` boolean array in claim order and a `citations` object mapping each cited chunk UUID to a boolean judgment. The dashboard reports the fraction of relevant answers, supported claims and accurate citations with their counts. An absent denominator stays unscored. Only use genuine reviewed answers. The benchmark never calls Gemini.

Run `npm run test:e2e` in `frontend/` after `npx playwright install chromium`. Ten browser checks cover citizen review/submission/tracking, admin review/requests, department responsibilities, answer scoring and missing-evidence guidance across desktop and mobile using explicit API fixtures. Backend tests separately exercise the real migrated PostgreSQL/PostGIS schema, role scope, concurrency, evidence privacy, conflicts and transactional audit/history. Audio decoding checks run when the optional ML dependencies are installed. Real BGE embedding/reranking and a synthetic positive speech recording were verified locally; CI does not download model weights or call Gemini.

## Privacy and deployment

Shared map/duplicate summaries expose approximate areas and category/status/date only. Exact coordinates, addresses, descriptions, names and evidence require ownership or live staff access. Nearby-radius membership uses the same coarse location to avoid reconstructing exact coordinates by repeated searches. Concentration overlays describe the filtered sample (up to 200 reports), not verified administrative boundaries or a city-wide census.

Uploads accept decoded JPEG/PNG/WebP up to 8 MB/12 megapixels; five per evidence type. Images are normalized and metadata removed. Local files are outside public web assets. For S3, set `STORAGE_BACKEND=s3`, `S3_BUCKET`, optional `S3_ENDPOINT_URL`, `S3_REGION`, and private credentials or workload credentials. Keep the bucket private; evidence is served through authenticated API reads, never public URLs. Browser tokens stay in memory; page reload requires sign-in.

Redis limits authentication to 10 requests/minute per IP, expensive assistant/intelligence routes to 20/minute per IP/token, normal API requests to 240/minute per IP/token, plus an IP cap (`API_IP_LIMIT`, default 600). Redis failures fail closed. JSON bodies are bounded to 1 MB; uploads have separate bounded limits. Do not disable limits in public deployments. Keep the API behind HTTPS, configure the exact frontend origin, protect database/Redis/Qdrant networking, rotate secrets, and back up PostgreSQL, private evidence and Qdrant together. Configure trusted proxy behavior for your actual deployment; arbitrary forwarded IP headers are not trusted by application code.

Compose is a local single-node deployment, not a managed production service. Use deployment-specific secrets, access controls, backups and resource limits before publishing. Qdrant is pinned to 1.20.0; upgrades from older persisted versions must follow each intermediate minor version after taking snapshots (see [Qdrant upgrade guidance](https://qdrant.tech/documentation/upgrades/)). Migration 0008 refuses downgrade while assigned status exists in current/history records; do not rewrite audit history to force a downgrade.

### Deployment checks and recovery

1. Build the frontend with the intended public API origin and set the matching `FRONTEND_URL` on the API. Keep `.env` private. For host deployment, use a TLS reverse proxy in front of the loopback bindings. Set proxy request limits and timeouts to accommodate uploads and CPU inference. Do not expose database, queue or vector ports.
2. Run `docker compose up --build -d --wait --wait-timeout 300`. The migration job should exit successfully. Check `docker compose ps`, the login page and `/api/v1/ready`. Verify the queue with `docker compose exec backend python -c "from app.workers.celery_app import ping; print(ping.delay().get(timeout=30))"`. Expect `pong`. Verify the vector store separately with the benchmark.
3. Before an upgrade, pause writes and indexing. Take a complete custom-format PostgreSQL dump with `pg_dump -Fc`, a Qdrant snapshot of `civic_documents_bge_m3`, and a matching backup of the private evidence volume or bucket. Keep backups encrypted outside the repository. Retain the prior image versions and configuration.
4. Rehearse recovery on a separate instance with PostGIS available. Create an empty database from `template0`, then run `pg_restore --exit-on-error --no-owner --no-acl -d RECOVERY_DB BACKUP_FILE` under the intended database owner. Restore the matching vectors and evidence. Confirm migration revision, document versions, vector IDs, authenticated evidence access and the worker round trip before switching traffic. Keep the original volumes intact until the recovery checks pass.

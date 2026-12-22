# Local verification and release scope

The [setup and verification guide](../README.md) covers deployment, source ingestion,
model caching, first administrator provisioning and recovery.

## Verified locally

- The backend suite passed on Windows and in Docker against PostgreSQL and PostGIS.
  The frontend passed type checking, client tests and desktop and mobile browser checks.
  Browser workflows use API fixtures. Backend integration tests use disposable schemas.
- The local deployment served the login page and readiness endpoint. A worker task
  returned through Redis. A database backup restored in a separate PostGIS instance.
- Eight government sources yielded 323 passages. All active passage IDs and versions
  matched Qdrant. The [17-question comparison](../backend/benchmarks/civic.json)
  used real retrieval results. The README records per-method metrics and misses.
- The Docker image retrieved Bengaluru water service evidence with offline model
  caches and generation disabled.

## Before public deployment

Configure the target's private secrets, origins, TLS and backups. Review the published
sources and service jurisdictions. The platform has no official government delivery
integration or verified ward boundaries. Gemini is optional. Live generation, vision
and answer quality still require provider access and reviewed examples if enabled.

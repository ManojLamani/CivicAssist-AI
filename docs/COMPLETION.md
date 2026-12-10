# Completion plan

Work stays on `feat/project-completion`; no new PR will be opened until requested.

The existing application provides registration, rotating sessions, private complaint
tracking, status history, departments, assignments, and operator membership management.

Remaining delivery stages, in order:

1. Citizen services: coordinates/PostGIS, private evidence, notifications, profile,
   resolution feedback, and administrative audit events.
2. Maps, citizen and operations dashboards, database analytics, and reviewed duplicate links.
3. Provenance-preserving document ingestion, hybrid retrieval, reranking, grounded
   generation, conversation history, and retrieval evaluation.
4. Human-reviewed classification/routing/priority suggestions, image and voice inputs.
5. Integration/security testing, responsive UI verification, Docker deployment documentation.

External services must be configured using local environment variables. Government
integrations and verified administrative boundaries must never be simulated. Source
corpora and evaluation results must have real provenance; unavailable dependencies
must produce explicit errors rather than fabricated answers or statistics.

Each stage requires tests before advancing. A successful build alone does not certify
production readiness. Deployment credentials, authentic source coverage, and live model
verification are release gates, not assumed outcomes.

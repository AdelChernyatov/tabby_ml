# Repository Coordination

This file coordinates work across the repository. Follow it before editing code,
documentation, configuration, or infrastructure.

## Ground Rules

1. Understand the codebase before making changes.
2. Make the smallest possible change that solves the problem.
3. Verify changes with real execution/tests, not assumptions.
4. Prefer evidence over speculation.

## Repository State

Tabby ML is an early-stage Python backend for an AutoML-light billing platform.
The current implementation contains:

- a minimal API stub in `app/api/server.py`;
- a placeholder worker loop in `app/worker.py`;
- environment-backed settings in `app/config.py`;
- Docker Compose services for API, worker, PostgreSQL, Redis, and MinIO.

The repository does not currently implement model training, billing, queue
processing, persistence, or OpenAI API calls. Treat those as planned surfaces
unless code is added with tests.

## Documentation Map

Use `docs/` as the source of truth for project documentation:

- `docs/README.md` - documentation index and repo snapshot.
- `docs/architecture.md` - current runtime components and boundaries.
- `docs/local-development.md` - local setup, environment, and verification.
- `docs/openai-harness.md` - intended OpenAI Harness role and integration plan.

When behavior changes, update the relevant document in the same change set.

## OpenAI Harness Coordination

The OpenAI Harness is documented as a planned orchestration and evaluation layer,
not as existing runtime code. Do not add OpenAI SDK, eval, or agent assumptions
to application behavior unless the implementation and verification are included.

When implementing OpenAI Harness work:

1. Keep the harness isolated from the core API, worker, storage, and billing
   boundaries until the contract is explicit.
2. Use structured inputs and outputs for datasets, run requests, grader results,
   and traces.
3. Keep secrets in environment variables and never commit real credentials.
4. Add targeted tests or executable checks for every new harness contract.
5. Update `docs/openai-harness.md` with the concrete code paths and commands.

## Verification Expectations

For documentation-only changes, run at least a repository tree check and inspect
the changed Markdown. For code or configuration changes, run the narrowest
available executable check that proves the changed behavior.

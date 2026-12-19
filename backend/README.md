# Backend scaffold

This directory is the shared Python/FastAPI backend workspace.

- `app/modules/policies` and `app/modules/recommendations` are owned by Sanket.
- `app/modules/claims` is owned by the project owner.
- `app/providers`, `app/db`, `app/api/v1/router.py`, and application startup are shared; coordinate edits before changing them.
- All Python dependencies, including module-specific optional groups, are declared in `pyproject.toml`.
- `alembic/versions` is reserved for coordinated PostgreSQL migrations.
- The scaffold contains no endpoint or business logic yet.

See the task breakdowns in the repository's `.devin` folder before implementation.

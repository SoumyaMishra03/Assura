# Database migrations

Place coordinated Alembic revisions in `versions/`. Keep migrations additive and review shared-table changes with both component owners before merging.

The current synthetic bootstrap schema and records are in `../../data/assura_prototype.sql`. Before adding migrations, agree which artifact is authoritative for fresh database setup and keep the other synchronized.

# Database migrations

Alembic revisions in `versions/` are the authoritative schema history. Keep migrations additive and coordinate shared-table changes with both component owners before merging.

`../../data/assura_prototype.sql` contains synthetic demo data and idempotent table definitions for the prototype. Keep it aligned with the migrations; never treat its fictional records as production data.

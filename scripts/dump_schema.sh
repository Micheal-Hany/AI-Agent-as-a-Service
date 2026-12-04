#!/usr/bin/env bash
# Run against YOUR business DB (read-only user is enough). Paste/upload the output file.
# Structure only: no rows, no data.
pg_dump --schema-only --no-owner --no-privileges "$1" > schema_only.sql
echo "wrote schema_only.sql"

# Dashboard UI test (jsdom, no browser needed)
Logs in as a servant and an admin against a real server (scripted LLM), checks RTL, class scope in the header, tool chips,
no trace button for servants, the admin details dialog, history, logout, and that HTML in messages is never executed.
```bash
cd ui-tests && npm install
# throwaway DBs, migrated (python scripts/migrate.py) and with the demo church data loaded:
export ADMIN_DATABASE_URL=... DATABASE_URL=... DATA_DATABASE_URL=... AI_API_KEY=none APP_DB_PASSWORD=... DEFAULT_TENANT_SLUG=ui
python server.py &      # seeds tenant "ui" (wipes any previous "ui" tenant!) and serves on :8770
npm test
```

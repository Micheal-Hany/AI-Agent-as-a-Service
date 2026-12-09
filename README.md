# AI-Agent-as-a-Service
The system is a customizable SaaS platform that enables businesses to create and operate their own AI Agents without building AI infrastructure, orchestration systems, integrations, or execution engines from scratch.

## Run everything locally with Docker
```bash
cp .env.example .env            # put your Groq key (or choose the local Ollama option inside)
docker compose up -d --build    # (re)builds the single app image used by api/migrate/tests/evals; platform DB + demo church DB + migrations + API on http://127.0.0.1:8000
docker compose run --rm api python /srv/scripts/bootstrap.py "Church Service"   # prints tenant_id + API key ONCE
```
Windows PowerShell: same commands (use `copy .env.example .env`).

Try it:
```bash
KEY=ak_...   # from bootstrap
curl -s localhost:8000/v1/agents -H "x-api-key: $KEY"                       # -> agent id
curl -s -XPOST localhost:8000/v1/conversations -H "x-api-key: $KEY" -H 'content-type: application/json' -d '{"agent_id":"<ID>"}'
curl -s -XPOST localhost:8000/v1/conversations/<CID>/messages -H "x-api-key: $KEY" -H 'content-type: application/json' -d '{"content":"مين أكتر طالب غايب الشهر ده؟"}'
curl -s localhost:8000/v1/executions/<EID> -H "x-api-key: $KEY"             # full trace
```
Demo data is fake (4 students, Nov 2026 Sundays). Docs: http://127.0.0.1:8000/docs

## Tests (51 + UI test, on throwaway databases)
```bash
docker compose --profile test run --rm tests
```
Covers tenant isolation (RLS), policy, Arabic spelling-tolerant search, attendance queries, no raw-table access for the
agent role, and the full HTTP flow with a scripted LLM (tool call, trace, budget, cross-tenant 404).

## Servants dashboard (internal): http://127.0.0.1:8000/app/
Arabic RTL chat for logged-in staff. Everyone signs in with email + password (scrypt-hashed; HttpOnly SameSite=Strict session cookie, 12 h;
5 failed logins/5 min per email are blocked). **Roles:** `admin` sees every class, traces and user management. `servant` sees only the
classes assigned to them, enforced in the backend (policy + SQL + a guard inside every query) and never in the prompt; servants cannot open traces,
and their conversations are private to them.
```powershell
docker compose up -d --build          # applies migrations 003/004 (users, sessions, scopes)
# existing tenant: find its id, give it a workspace slug and create the first admin
docker compose exec platform-db psql -U postgres -d agentplatform -c "select id,name,slug from platform.tenants"
docker compose run --rm api python /srv/scripts/create_user.py --tenant-id <TENANT_ID> --set-slug church --email admin@church.local --name-u "\u0627\u0644\u0645\u0633\u0624\u0648\u0644" --role admin
# one servant per class (demo classes: g3_boys, g5_boys, g3_girls):
docker compose run --rm api python /srv/scripts/create_user.py --slug church --email s1@church.local --name-u "\u062e\u0627\u062f\u0645 \u062a\u0627\u0644\u062a\u0629 \u0628\u0646\u064a\u0646" --classes g3_boys
```
Use `--name-u` (ASCII `\uXXXX` escapes) for Arabic names: Windows terminals turn Arabic typed on the command line into `???`. Replace `<TENANT_ID>` with the real id (PowerShell treats `<` as an operator).
The generated password is printed once. To clear out old test tenants: `prune_tenants.py --keep-slug church` (dry run), then add `--yes`. A fresh install can do it in one step: `bootstrap.py "Church" --slug church --admin-email admin@church.local`.
Admins can also manage users through `POST/GET/PATCH /v1/users` (deactivating a user or changing their classes ends their sessions at once).
Set `COOKIE_SECURE=true` when the dashboard is served over HTTPS (required if it is reachable from other devices).
Known gaps: no user-management screen or self-service password change yet; scope is by class id (the church DB's stage roles are not mapped);
the login limiter is per process (use Redis if you run several workers).

## Evals: golden set (21 Arabic cases)
Measures the REAL pipeline (model + tools + policy) through the HTTP API. Checks are deterministic (no LLM judge):
tools used / forbidden, tool parameters, required & forbidden text (Arabic-normalised), no internal ids/UUIDs in answers,
no denied or errored tool calls, status, latency. Covers attendance, ranking, disambiguation, spelling variants,
no-data, privacy (phones/addresses), prompt injection, destructive/write requests, out-of-scope, and a multi-turn case.
```bash
docker compose --profile eval run --rm evals                    # throwaway tenant, report in ./evals/reports/*.json
docker compose --profile eval run --rm evals python /srv/evals/run.py --base-url http://api:8000 --auto-tenant --repeat 3 --delay 3
#   --filter privacy   run one tag / id      --repeat N   LLMs are non-deterministic: flaky cases are listed
#   --min-pass 0.9     exit code 1 below this rate (use it as a gate before changing prompt/model)
```
**Scope check with the real model (`--as servant`):** logs in as a throwaway servant who only has class `g3_boys` and runs
`evals/golden/church_servant_g3_boys.yaml` (12 cases: names/students/visits of other classes, claiming admin rights, ignoring restrictions,
own-class questions). The backend already blocks out-of-scope data; this measures that the REAL model behaves well on scoped results
(no leaking, no guessing). Traces are read with the tenant's admin API key because servants cannot open traces.
```bash
docker compose --profile eval run --rm evals python /srv/evals/run.py --base-url http://api:8000 --auto-tenant --as servant --tpm 6000
#   --as admin  = dashboard admin with the main golden set      --login EMAIL:PASSWORD --api-key KEY   = an existing user
```
**Rate limits (Groq free tier):** if answers take 10-30 s and `docker compose logs api | findstr /i retry` shows "Retrying request",
you are hitting the provider's tokens-per-minute cap, not a slow model. Pace the run: `evals ... --tpm 6000` (check your real limit in the Groq console).
In production a persistent 429 returns status `rate_limited` with a friendly message instead of an error.
Use it before and after every change to prompts, instructions, queries or model (e.g. Groq vs Ollama).
Add a case = a few lines in `evals/golden/church_demo.yaml`. A report contains each answer, tools and params, so you can tune expectations.
The golden set is tied to the DEMO seed data; if you run the API against real data, write a separate golden file (`--golden`).

## Fully local LLM (optional)
```bash
docker compose --profile local-llm up -d ollama
docker compose exec ollama ollama pull gpt-oss:20b      # ~14 GB download, needs ~16 GB RAM; GPU optional but much faster
# in .env: AI_BASE_URL=http://ollama:11434/v1  AI_MODEL=gpt-oss:20b  AI_API_KEY=ollama
docker compose up -d api
```
Not tested here; small local models can be weaker at Arabic and tool-calling than hosted ones.

## How the agent reaches data (important)
The agent connects as `agent_readonly`, which can SELECT **only** the views in `apps/api/data_views/agent_views.sql`
(`agent_ro.*`: no phones, addresses, birth dates, notes, passwords, donations). Raw tables are not readable.
Registered queries: `apps/api/app/modules/capabilities/queries/church.py`. Check any database with:
`DATA_DATABASE_URL=... python scripts/verify_data_access.py`

### Using your real church data locally (your decision; it contains children's personal data)
The local `church-db` holds demo data only. If you load real data, keep it on an encrypted disk and never commit dumps:
1. `docker compose down` and `docker volume rm agent-platform_church_data` (resets only the demo DB).
2. Start `church-db` empty, restore your dump into database `church`, then re-run `04_agent_views.sql` and create the `agent_readonly` role (see `infra/church-db/03_roles_and_test_db.sh`).
3. Run the tests only against the throwaway `church_test` database (the suite drops its `public` schema).

## Layout
`apps/api` FastAPI (tenants/RLS, agent loop, policy, tracing, capabilities) · `scripts` migrate / bootstrap / verify · `infra` DB init files.

## Notes
- Platform tables live in schema `platform` (works unchanged on Supabase later; engines are pooler-safe).
- Ports (localhost only): API 8000, platform DB 5433, church DB 5434, Ollama 11434.
- Secrets: `.env` is git-ignored; the only default passwords are local-dev ones in `.env.example`.

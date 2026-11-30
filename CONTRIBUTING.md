# Contributing to FloorMesh

Thanks for your interest in FloorMesh! This guide covers the development
workflow. By participating you agree to follow the
[Code of Conduct](CODE_OF_CONDUCT.md).

## Development environment

### With Docker (recommended)

You only need Docker with Compose v2.20+. The dev image
(`deploy/dev/Dockerfile`) bundles Python, uv, Node.js, git and pre-commit.
Dependencies are kept in named volumes, not in your checkout.

```sh
cp deploy/.env.example deploy/.env    # set FLOORMESH_UID/GID to `id -u` / `id -g`
docker compose up                     # backend :8000 + frontend :5173, hot reload
docker compose run --rm tools scripts/check.sh    # every CI gate
docker compose run --rm tools bash                # a shell with the full toolchain
```

The container entrypoint keeps dependencies in sync with `backend/uv.lock` and
`frontend/package-lock.json`. To change dependencies, run the package manager
inside the container, for example:

```sh
docker compose run --rm tools bash -c 'cd backend && uv add <package>'
docker compose run --rm tools bash -c 'cd frontend && npm install <package>'
```

Enable the Git pre-commit hook, which runs inside the tools container:

```sh
git config core.hooksPath .githooks
```

The `tools` service starts PostgreSQL and RustFS (S3) first: tests that need a
database get a throwaway one, and S3 tests get their own bucket.

On a machine shared with others, a CI runner for instance, `FLOORMESH_DEV_CPUS`
in `deploy/.env` caps the CPUs each container running the code may take (the
checks, the acceptance suite's runner, the backend and the web client).
On a machine that stays on, `FLOORMESH_DEV_RESTART=unless-stopped` brings the
stack back by itself when Docker or the machine restarts, with the settings the
scripts below gave the backend, and `FLOORMESH_DEV_TZ` sets the time zone of the
services writing local times in their logs. The tests stay on UTC, as in CI.

To sign in through an identity provider, `scripts/dev-sso.sh` starts Keycloak
(profile `sso`, realm `floormesh-demo` with users in groups) and the backend
with it: see [deploy/dev/keycloak/README.md](deploy/dev/keycloak/README.md).
To sign in with external access tokens, `scripts/dev-jwt.sh` starts a token
service that issues them as an intranet's identity service does (profile `jwt`)
and the backend trusting it: see
[deploy/dev/token-service/README.md](deploy/dev/token-service/README.md). Each
script keeps the other's when it runs.

### Database migrations

Schema changes are Alembic migrations. After changing `floormesh/storage/tables.py`:

```sh
docker compose run --rm tools bash -c 'cd backend && uv run alembic revision --autogenerate -m "describe the change"'
```

Review the generated file, because autogenerate is a starting point, not a
result. A test fails if the models and the migrations disagree. The backend
applies migrations on start in development (`floormesh db upgrade`).

### Native toolchain

You need Python 3.12+, [uv](https://docs.astral.sh/uv/), Node.js
`^22.18 || >=24.12` and [pre-commit](https://pre-commit.com). Tests that need
PostgreSQL or S3 read `FLOORMESH_TEST_DATABASE_URL` (a URL to a maintenance
database, e.g. `postgresql+asyncpg://user:password@localhost:5432/postgres`),
`FLOORMESH_TEST_S3_ENDPOINT`, `FLOORMESH_TEST_S3_ACCESS_KEY` and
`FLOORMESH_TEST_S3_SECRET_KEY`. Without them, those tests are skipped.

```sh
(cd backend && uv sync)
(cd frontend && npm ci)
pre-commit install
scripts/check.sh
```

Run the dev servers with
`uv run uvicorn floormesh.api.app:create_app --factory --reload` in `backend/`
and `npm run dev` in `frontend/`.

## Acceptance suite

`frontend/e2e/` checks the acceptance criteria of each iteration in a
browser, against a running stack. The first iteration's (`c0`-`c8`) cover
sign-in and permissions, the demo site, live entities, popups, widget states,
MQTT in and out, editing maps and views, and share links; the second's
(`i2-editor`) the map editor: a map drawn from scratch, the demo map corrected
then rolled back, two editors on one draft, viewers kept out; the third's
(`i3-draggable`) entities moved by hand: an access point dragged and the AGVs
roaming to it, permissions and share links, the widgets' constraints; the
fourth's (`i4-widget-studio`) the widget studio: a widget made from scratch and
published while a viewer watches, drafts, rollbacks, clones of system widgets,
unsafe files; the fifth's (`i5-3d`) 3D, read through the engine's `inspect()`
(development builds hang the engine on the map's stage); the sixth's
(`i6-3d-editor`) the 3D editor: heights and levels dragged with handles, undo
across 2D and 3D, a camera on a wall, a cart moved in 3D, other floors, the
clash checks, clicking where the engine's `screenOf` says; the seventh's
(`i7-links`) links, read from the WebSocket frames a page receives and the
engine: associations and candidates, a cable routed again within a second, a
cable laid and edited in the map, ports and ends colouring it, reports, what
views and permissions keep out, a riser between two floors; the eighth's
(`i8a-models-openings`) procedural models and openings: a model for every
widget in 3D, a generator's form and preview in the studio, cabinets as high
as their units with their switches at their slots, walls cut by doors and
windows, doors opened by a contact, a piston and a receiver on MQTT (partly
open, stuck, forced), openings drawn in the editor in 2D and 3D, and views
that show doors without their devices; and (`i8b-history`) the history: the
AGVs replayed as they were 30 minutes ago at 10× and Live again without
reloading, an entity replayed only while it matched the view's filter, the
timeline's markers and `?at=`, associations, cables and doors as they were, an
hour of WiFi heatmap with its dead zones and the next one after an access
point moved, stays in zones as the events say, people in the past, and an hour
replayed at 60× with the page responsive; the ninth's (`i9-places-alarms`)
windows and dock areas, a view's default layout, places in the editor and the
Places panel, widget actions and device commands, the workbench and the time
clock, alarms taken in charge and shelved, alarms in the history, and twelve
live windows costing the main thread next to nothing; and (`i9-shop-floor`) the
demo's production hall: sirens sounded by alarms and told on MQTT, a siren out
of order, people on the walkways, operators and their team leader, the
toilet's privacy, an evacuation and its roll call; and the tenth's
(`i10-operations`) running it for real: a password an administrator chose
changed before anything else, signing in through Keycloak (teams from its
groups, lost with them, live views closed within a second of signing out; it
needs `scripts/dev-sso.sh`, and is skipped without), an API token for one view
on GraphQL and the WebSocket and cut off within a second of its revocation, a
connector made on the Connectors page (its mapping tried, its entities within
2 s, changed, stopped without going offline), and the page read-only without
`connectors:manage`; and the eleventh's (`i11-*`) the intranet: tokens of its
identity service as bearers and sessions, its people signing in with FloorMesh's
form, view makers and the Users page; FloorMesh in its pages (the framed view,
its events and commands, the light components, a page FloorMesh does not trust
getting nothing); integrations (hosts, secrets, limits, a vehicle's action asking
the fleet manager); a cable's window, a cabinet's front, devices falling silent,
their messages and the probes that ask about them; and cards on the map, in
windows, written with a preview, and in an intranet page; and the twelfth's
(`i12-*`) the warehouse and its people: a row of racks coded by its pattern in
the editor, a code by hand surviving a new numbering and a code given twice
stopping the publication, the demo's locations coloured by their state, a change
reaching a location's window, an article's locations, search on the map and from
an intranet page, a vehicle's target; a person dragged onto a bench, the planning
system hearing it once, signed and tried again, what it writes coming back to no
one, an old revision refused, pseudonyms on the benches and nothing where people
are hidden, assignments' history with `persons:full`, and `webhook-in`; and the
thirteenth's (`i13-*`) energy: a SunSpec meter read over Modbus on the map within
15 s, its instance in error and the meter offline once its device is gone; the
Energy panel's indicators, places, meters and unmetered shares, its CSV, a
baseline's saving and its report to print, and places coloured by their power;
the Asset Administration Shell: a demo machine's AASX package imported on the
Assets page and its nameplate and documents in its window, and the production
view as an AAS repository for a token of its own (a page at a time, a machine's
nameplate, a meter's hourly totals; no other view, no people, nothing without a
token). It
needs `scripts/dev-jwt.sh` (the token service plays the intranet and the systems
taking webhooks, its pages on FloorMesh's site). It needs some past: a fresh stack
makes up an hour at first start (`FLOORMESH_HISTORY_BACKFILL`), and months of
meters and pieces (`FLOORMESH_HISTORY_TOTALS_BACKFILL`: two in CI, a month of
reference for the demo's baselines; thirteen in the development stack). It uses
the demo data, and it removes (or rolls back) what it changes. `-g "iteration 2"`
runs one iteration.

Some criteria are checked by the unit suite instead, where they need time or
load a browser run cannot give: a workbench slower than its shift for minutes,
breaks and needs on the crews' schedules, notifications retried until
delivered, and iteration 9's performance (the alarm tick with 200 workbenches,
50 rules and 30 sirens; a route across 200 m by 100 m); a connector's delivery
waiting in the outbox across a restart of the backend, and articles found through
an integration; an hour's total across a meter's reset and a restart, the days the
hour changes, indicators as ratios of sums, the demo's baselines against the saving
its past was made with, the demo's rule on electricity used out of work (it waits
for a planned stop), and 500 meters every 10 s; hostile AASX packages, the `aas`
connector against the emulator, and IDTA's test engines on a view's AAS repository
and the emulator's. The warehouse's scale (2,400 and
10,000 storage locations) is measured by `scripts/bench/locations.py`
([performance.md](docs/performance.md)).

```sh
docker compose up -d --wait
docker compose run --rm tools bash -c 'cd frontend && npx playwright install --with-deps chromium'  # once per container, or:
PW_TEST_CONNECT_WS_ENDPOINT=ws://<host>:4000/ FLOORMESH_E2E_BASE_URL=http://<address the browser reaches>:5173 \
  docker compose run --rm tools scripts/acceptance.sh   # with a shared `playwright run-server` (v1.64)
```

`FLOORMESH_E2E_BASE_URL` is where the **browser** finds the web client: from a
shared Playwright server, use an address that server can reach, not
`localhost`. The agent's specs (`i23-agent`, the map editor's; `i24-view-agent` and
`i25-view-agent-acts`, a live view's) need its service playing the suite's script, never a model
([docs/agent.md](docs/agent.md#without-a-model)): `docker compose --profile agent build
agent` when `agent/` changed (the service runs from its image), then
`FLOORMESH_AGENT_SCRIPT=/etc/floormesh-agent/e2e.yaml docker compose --profile agent up -d
--no-deps agent`. Reports go to `frontend/e2e-report/`. CI runs the suite after the
gates, on each push to `main`, each night and on demand.

The suite's browsers speak English, as the unit tests do, so the texts tests look for are the
English ones. Some specs open contexts in another language: a map made from nothing in
Italian, published and live (`i26-italian`), an operator in a live view who finds a cart and
takes its alarm in charge (`i27-operator`), a «?» opening its guide (`i27-help`), and the
pages of making a map (`i26-accessibility`) and of views, widgets, connectors,
administration and the help (`i27-accessibility`), in English and in Italian, with no serious
or critical accessibility violation for axe-core (WCAG 2.2 AA; moderate and minor ones are
left to the audits).

Iteration 11's intranet must be on FloorMesh's site, as on a developer's machine
where both are one host with two ports: `FLOORMESH_E2E_SITE_URL` (FloorMesh as the
intranet's pages reach it, the base URL by default) and `FLOORMESH_E2E_INTRANET_URL`
(the token service, port 8190 of the same host by default).
`FLOORMESH_E2E_ELSEWHERE_URL` is any page of the same site that FloorMesh does not
trust (another port of the host): without it, criterion 7 is skipped.

The whole suite takes about an hour. While you work on a change, run the spec
files it touches; before you push one that other iterations' pages share, run
the **quick part**, about a quarter of the suite: the criteria tagged `@smoke` in
their titles (a few quick, steady ones from each iteration, all of the first and
the tenth) and the current iteration's spec files:

```sh
docker compose run --rm tools scripts/acceptance.sh --grep "@smoke|i13-"
```

Tag a criterion `@smoke` when it is quick (under a minute or so), steady on a
busy machine, and the one that would fail first if its iteration broke. When an
iteration ends, tag a few of its criteria.

A test that fails only on a busy machine (CI's runner shares its CPUs) usually
fails the same way here once the CPUs are busy: `scripts/with-load.sh <cpus>
<command>` runs the command while that many CPUs are kept busy by a throwaway
container, removed at the end. Half the machine's CPUs is a busy evening in CI:

```sh
scripts/with-load.sh 2 docker compose run --rm -T tools scripts/acceptance.sh e2e/i3-draggable.spec.ts --retries 0
```

A run's report, traces and screenshots are its `e2e-report` artifact (see
[Continuous integration](#continuous-integration)), when its upload gets through: a large
one (a failed test's traces) may be cut short by a proxy on the way, which the job's log
says, and the job still stands or falls by its tests. The stack's log (`stack.log`) and
what tests keep of what they saw (`looks.json`) go up first, as the small `e2e-logs`. A test's actions and page loads
give up after 30 seconds, saying where they waited. Popups that events open by
themselves (the demo's AGVs entering danger zones) are off in every browser of the
suite: a test of them turns them on with `autoOpen(context)` (`e2e/support.ts`).

A criterion that gives the server a time (a cable routed again within a second, live
views closed within a second of a sign-out) is measured with the server's clock or
the browser's: the events' own times, a response's network timing
(`response.request().timing()`), a page's `Date.now()` handed to the test. Not from
when the test asked for a click: on a busy machine the click's way to the browser,
and Playwright's way back, take seconds that are not the server's.

What made tests fail on a busy machine, and what keeps them steady:

- **Readings sent together arrive one by one.** Wait for what the last one does,
  not for a status an earlier one may already give (`reaches(…, attributes)` in
  `i8a-models-openings.spec.ts`).
- **Pages draw while they are open.** Close a page whose part of the test is over,
  above all one in 3D: the shared browser draws in software, and its scene slows
  the next page down. Switch to 3D with `to3d(page)`: the click builds the scene
  before it returns.
- **Rates and lengths against the time the test had**, not against a fixed figure:
  on a busy machine the steps before the first piece take minutes.
- **A 500 or a 412 in the trace is a bug, not a slow machine.** Two requests at
  once are what a busy machine brings out (a draft made twice, right after a
  publication, found that way).
- **Do not save files under `backend/` or `frontend/src/` while the suite runs**:
  the development backend reloads, and whatever ran then fails.

A test is steady when two whole runs in a row pass with `scripts/with-load.sh 2`
and `--retries 0`, with the backend restarted before each.

## Quality gates

CI runs, and `scripts/check.sh` reproduces:

- **Backend:** `ruff check`, `ruff format --check`, `mypy` (strict),
  `lint-imports` (module boundary contracts), `pytest`; then, apart, the tests that time
  code against a budget (marked `performance`: a route in 50 ms of CPU, a year of a place
  read in a second). A bound that only makes sure nothing hangs (seconds for what takes
  milliseconds) stays with the other tests.
- **Frontend:** `oxlint` + `eslint`, `prettier --check`, `vue-tsc`, `vitest`,
  `vite build`.

Module boundaries are part of the architecture and are enforced by tooling:
`floormesh.core` depends on nothing else in the package, only `floormesh.api`
may use the web framework, and the engine (`frontend/packages/engine`) must not
import Vue nor the application, its core (`src/core`) not even FloorMesh's plugin
and contracts. See
[docs/architecture.md](docs/architecture.md).

## Changing the DXF importer

Generators give primitives their ids in the order of the shapes an importer makes, and
zones, views, `suppress` lists and sketches name those ids: a change to the DXF importer
that only makes it faster must give the same shapes, in the same order. The importer of
0.7.0 is kept as the reference (`backend/tests/mapping/dxf_reference.py`), and
`tests/mapping/test_import_reference.py` compares the two on the demo's drawings and on
drawings Hypothesis makes up. On drawings of your own, which may stay on their machine
(both print numbers only):

```sh
# A drawing, with the sources a manifest would give it (YAML, without `file`):
docker compose run --rm -T -v /path/to/drawings:/drawings:ro tools bash -c \
  'cd backend && uv run python ../scripts/bench/same_import.py /drawings/plan.dxf --source "{merge: true}"'
# Every published map of the development stack, built twice:
docker compose exec -T backend uv run python ../scripts/bench/same_maps.py
```

A change that is meant to change what is imported bumps `PIPELINE_REVISION` and changes
the reference the same way.

## Changing contracts

Models that cross a process boundary are exported to
`contracts/floormesh.schema.json` and to the frontend types in
`frontend/packages/contracts/src/contracts.ts` (the `@floormesh/contracts` package)
([ADR-0003](docs/adr/0003-contract-generation.md)). The documents' schema
(`contracts/documents.schema.json`) is also compiled into the frontend's
validators (`frontend/src/generated/validators.js`), so that the browser runs
no generated code. After changing one, regenerate them and commit them with
your change:

```sh
docker compose run --rm tools scripts/generate-contracts.sh
```

The test suites fail when the generated files are stale.

## Continuous integration

`.gitea/workflows/ci.yml` runs every gate of `scripts/check.sh` and the
pre-commit hooks for each push to `main`, each pull request, each night on `main`
and on demand, on the project's own runner (label `floormesh`), which has a
machine of its own ([ADR-0053](docs/adr/0053-the-whole-suite-on-each-push-to-main.md)).
Run the same gates before pushing (the pre-commit hook and `scripts/check.sh`):
CI runs them again on a clean checkout, not as a first check. The runner drives
Docker Compose on its machine: the jobs run the development stack as a
contributor does, under the project name `floormesh-ci` and with
`deploy/ci/compose.yaml`, which publishes no port and builds an image of its
own, so it runs next to a developer's stack. To run what CI runs:

```sh
docker compose -p floormesh-ci -f deploy/docker-compose.yml -f deploy/ci/compose.yaml \
  run --rm -T tools scripts/check.sh
```

A machine that runs several projects' tests may have a queue of performance tests, so
that two tests that time code never run at once: `scripts/check.sh` runs the
`performance` tests through it (`scripts/perf-slot.sh`) when `PERF_SLOT_URL` (its
server) and `PERF_SLOT_TOKEN` (the project's token there) are set, and as they are
otherwise. CI takes them from the repository's variable and secret of these names. To
use the queue when running the gates in the development container:

```sh
PERF_SLOT_URL=… PERF_SLOT_TOKEN=… docker compose run --rm -T \
  -e PERF_SLOT_URL -e PERF_SLOT_TOKEN tools scripts/check.sh
```

A test that waited too long for its turn, or found the queue full, is told as not
measured (a warning), not as failed.

After the gates comes the acceptance suite, on a fresh stack of its own
(`floormesh-e2e`, removed with its volumes at the end) that signs in through
Keycloak (`scripts/dev-sso.sh` with `FLOORMESH_COMPOSE`) and an intranet's
tokens (the token service started first, so that the backend starts once), with
a Playwright server of the frontend's version next to it and a front that puts
the web client, the token service and an untrusted page on one site, `site` (the
`e2e` profile of `deploy/ci/compose.yaml`, `deploy/ci/site.conf`). The map editor's
agent is built there and plays the suite's script: CI never calls a model. The whole
suite runs on each push to `main`, each night at 01:30 UTC on `main` and on
demand (Actions → ci → Run workflow), never for a pull request. A newer push to
`main` cancels the run of the one before, so push changes together rather than
one at a time. Run it on demand when an iteration ends and before a release, if
no push's run passed on that commit. Its report and traces are the run's `e2e-report` artifact, on
the run's page or through the API with a token that reads the repository:
`GET /api/v1/repos/{owner}/{repo}/actions/runs/{run}/artifacts` gives its `id`, and
`GET …/actions/artifacts/{id}/zip` the zip (Gitea's API serves only artifacts of
`upload-artifact` v4, hence the workflow's fork of it). The suite takes about an
hour, more when the machine is busy; it stops itself after 100 minutes in CI
(the job after 110), so a slow run still keeps its report and stops its stack.

`.gitea/workflows/cleanup.yml` clears, each morning at 05:00 UTC, what the jobs leave on
the runner's machine, and nothing of other projects: release images but the last two
(the registry keeps them all), stopped containers of `floormesh-ci` and `floormesh-e2e`,
and volumes a cut-short suite left. Run by hand, it only says what it would remove unless
`dry_run` is off.

The public repository on GitHub receives each release as one commit
([ADR-0076](docs/adr/0076-published-as-a-snapshot-per-release.md)). There
`.github/workflows/ci.yml` runs the same gates and pre-commit hooks in the development
stack, for each push to `main` and each pull request, but for the tests that time code
(`FLOORMESH_PERFORMANCE=skip`: a hosted runner shares its time with others' jobs), and
`.github/workflows/codeql.yml` scans the Python and TypeScript code. The acceptance suite
runs only on the project's own runner, before a release is tagged.

## Commits and pull requests

- Use [Conventional Commits](https://www.conventionalcommits.org/):
  `feat(core): …`, `fix(mapping): …`, `docs: …`, `chore: …`, `test: …`.
  Scopes follow the modules: `core`, `connectors`, `mapping`, `widgets`,
  `views`, `auth`, `api`, `storage`, `engine`, `frontend`, `deploy`.
- Keep each pull request focused. Include tests for behaviour changes and update
  the docs in the same change.
- Everything in the repository (code, comments, docs, commit messages) is
  written in English.
- On GitHub, open the pull request against `main`. The repository there receives each
  release as one commit (ADR-0076), so a pull request is not merged as it is: once
  reviewed, it is applied in the project's source repository with you as co-author
  (`Co-authored-by:`), and the release that brings it closes it. Dependabot's pull
  requests go the same way.

## Migrations and releases

A change to the database comes with an Alembic migration
(`uv run alembic revision --autogenerate -m "…"` in `backend/`). The migrations
must bring every earlier release's data up to date, and a test checks that they
do. `tests/storage/test_backup.py` restores a backup made at the previous
release's schema (`tests/storage/data/backup-<revision>.tgz`) and checks that
nothing is lost.

A release:

1. sets the version in `backend/pyproject.toml` and `frontend/package.json`
   (Semantic Versioning, 0.x for now);
2. prepends `scripts/changelog.py --since <previous tag> --version <version>` to
   `CHANGELOG.md`;
3. makes the backup fixture of that release's schema again (`REVISION` in
   `tests/storage/old_backup.py`, then
   `docker compose run --rm tools bash -c 'cd backend && uv run python -m tests.storage.old_backup'`),
   for the next one to test against;
4. waits for the whole acceptance suite to pass on that commit (the night's run,
   or one on demand) with no test flaky, that is passed only on its retry:
   `scripts/ci-flaky.py --commit <sha> --any` says so, and `--last 3` how clean
   the latest runs were (with `GITEA_URL`, `GITEA_REPOSITORY` and a `GITEA_TOKEN`
   that reads the runs and their logs);
5. is tagged `v<version>`, on a commit without `[skip ci]` anywhere in its message,
   not even quoted in the body: Gitea
   would skip the release workflow too.

The tag's push runs `.gitea/workflows/release.yml` on the project's runner:

- it checks that the tag is the code's version;
- it checks that the whole acceptance suite passed on the tag's commit
  (`scripts/full-suite-passed.mjs`), in a run with no test flaky
  (`scripts/ci-flaky.py`). The workflow's own token reads the runs and their
  logs, or the secret `CI_READ_TOKEN` if it cannot;
- it builds the production image;
- it writes its SBOM (syft, SPDX and syft JSON);
- it checks the licences of what it ships: the image's Python packages, and the
  frontend's production dependencies, which its bundle is made of
  (`scripts/licences.py`, against the licences that go with Apache-2.0);
- it makes the release with the notes of `scripts/changelog.py`, and the SBOM and
  the licences attached;
- it pushes the image to the registry as `<version>` and `latest`, a piece at a
  time (`scripts/push-image.sh`): the registry is behind a proxy that refuses
  requests of more than 100 MB, and `docker push` sends each layer in one.

The registry takes the repository secrets `REGISTRY_USER` and `REGISTRY_TOKEN` (a
token with `write:package`); it refuses the workflow's own token, so without them
the push fails.

To run the workflow of a tag again, push the tag again: delete it on the remote
(`git push origin --delete v<version>`) and push it (`git push origin v<version>`).
A release the tag already has is kept, and gets the files it lacks. When only the
image's push failed, run the `image` workflow by hand with the tag
(`.gitea/workflows/image.yml`): it checks the tag as the release workflow does,
builds the tag's image and pushes it with the scripts of `main`.

Once released, the tag's tree goes to GitHub as one signed commit with the same tag,
after a check for secrets and for private names (ADR-0076). There the tag runs
`.github/workflows/release.yml`: it checks that the tag is the code's version, builds the
production image, writes its SBOM, checks the licences of what it ships, makes the release
with the version's section of `CHANGELOG.md` (a pre-release while the version is 0.x) and
pushes the image to GHCR as `<version>` and `latest`.

## Architecture decisions

Non-trivial decisions are recorded as ADRs in [docs/adr/](docs/adr/). Copy
`0000-template.md`, take the next number and open it together with the change
it motivates. ADRs are never rewritten: supersede an old one with a new one.

## Security issues

Please do **not** open public issues for vulnerabilities. Follow
[SECURITY.md](SECURITY.md).

## License

By contributing you agree that your contributions are licensed under the
[Apache License 2.0](LICENSE), as described in its section 5.

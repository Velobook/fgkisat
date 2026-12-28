# Disc golf competitions on the map

[Suomi](README.md) | English

**Site: [frisbeegolfkisat.fi](https://frisbeegolfkisat.fi/)**

Shows upcoming [Disc Golf Metrix](https://discgolfmetrix.com) competitions on a map and in a list. The local version supports Finland (FI), Estonia (EE), Latvia (LV), Lithuania (LT), and France (FR); the published export still uses the older single-country format. Competitions can be filtered by date, distance, registration status, and duration. Series and weekly competitions have their own tabs. Registration always takes place on Metrix via the link on each competition.

The site is non-commercial and is not operated by Disc Golf Metrix. Data is obtained from the Metrix API with permission. Missing information is not guessed.

## Two versions

| | Public site | Local version |
|---|---|---|
| Where it runs | GitHub Pages; no application server | On your computer (`127.0.0.1`) |
| Data retrieval | Stored data; the current workflow does not fetch | Background scheduler in the application, if enabled |
| Integration code | GitHub Actions secret | Local `.env` file |
| Filtering | In the browser (`static/core.js`) | On the server (`app/filters.py`) |
| Distance | Straight-line | Driving distance via OSRM, with straight-line fallback |
| Home location | Browser `localStorage` | `data/settings.json` |

The interface is available in Finnish, English, French, Estonian, Latvian, and Lithuanian. It remembers the selected language in the browser; on first use it selects a supported browser language or falls back to Finnish.

### Countries and existing data

In the local version, select one country at a time. Competitions are stored separately by country and the map recentres on the selected country. Coordinate validation uses approximate regions, not precise national borders.

Older competitions whose country is not confirmed remain separate: they are never automatically assigned to Finland or another country. When available, they appear as **Previous data (country unconfirmed)**. If no country sync has succeeded, this option is initially selected; choosing a country shows only that country's data. The `competitions`, `status`, `route`, and `geocode` API endpoints accept `country_code`; callers omitting it continue to use legacy data.

The GitHub Pages workflow still exports version 3, so country selection is not yet available there. Its existing export command now uses stored data without fetching. A version 4 country snapshot and its browser reader exist, but the workflow has not been connected to them.

**Important:** the local application and GitHub Actions have separate databases and request histories. Do not run multiple synchronizers with the same Integration code. Disabling local automatic synchronization does not disable manual refresh or an explicitly synchronized export.

## Project structure

| Path | Purpose |
|---|---|
| `app/metrix/api.py` | Metrix API request and parsing; exclusion of non-public competitions |
| `app/metrix/sync.py` | Legacy entry point and shared processing |
| `app/metrix/country_sync.py` | Country-isolated competition synchronization |
| `app/metrix/sync_coordinator.py`, `cycle_runner.py`, `request_guard.py` | Persistent complete-cycle reservations, execution and request authorization |
| `app/metrix/locate.py` | Venue location using the course registry or Nominatim |
| `app/export.py` | Builds the static public site in `site/` |
| `app/main.py`, `app/api/` | Local FastAPI server and endpoints |
| `static/` | HTML and vanilla JavaScript frontend; no build step |
| `static/i18n/`, `static/i18n.js` | Translations and language selection |
| `static/core.js` | Browser filtering, series, and straight-line distance |
| `static/venues.js` | Map markers and grouping of nearby courses |
| `static/date-presets.js`, `static/panel-nav.js` | Date presets and mobile information-panel navigation |
| `static/store.js` | Browser-side equivalents of the API calls in static mode |
| `static/vendor/leaflet/` | Unmodified Leaflet 1.9.4 distribution |
| `.github/workflows/publish.yml` | GitHub Pages workflow; its current export runs without a fetch |
| `tests/` | Automated tests and fixtures; competitions are fictional or anonymized, while some courses are real public registry entries |

## Metrix Integration code

The API requires a personal Integration code from your Disc Golf Metrix account settings.

- **Locally:** put it in `.env` as `METRIX_INTEGRATION_CODE`. The file is ignored by Git.
- **For publication:** store it as the GitHub Actions secret `METRIX_INTEGRATION_CODE`.
- Never put it in the repository, frontend, messages, or command line.

The code is sent in the API request, not intentionally stored in the database, cache, logs, or exported site. Error messages are redacted; tests check for leaks, and the publication workflow checks `site/` and `data/` before saving or publishing.

## Public site and export

### Build and try locally

Install [`uv`](https://docs.astral.sh/uv/) and configure the Integration code in `.env`. Dependencies are installed in the project's `.venv`.

```sh
uv sync
uv run python -m app.export             # build from stored data, without a fetch
uv run python -m app.export --sync      # explicitly request a complete country cycle, then build
python -m http.server -d site --bind 127.0.0.1 8080
```

Open <http://localhost:8080>. Use `--sync` only on the designated sender after confirming Metrix policy. Processes using the same database share cycle reservations; separate databases do not coordinate.

- `site/data/competitions.json` holds raw competition data. Registration status, distances, and filters are computed in the browser.
- `generated_at` is the last successful fetch time, not the build time. The site warns when data is over a day old.
- A failed fetch leaves the existing data file untouched and exits with an error.
- `site/` is ignored by Git. The build copies the frontend and writes `site/config.js` for static mode.

To test the version 4 country snapshot without contacting Metrix:

```sh
uv run python -m app.export --country-snapshot --no-sync
```

This requires at least one successful country sync in the local database. The GitHub workflow does not yet use this export.

### Publish to GitHub Pages

GitHub Pages serves prepared static files. The existing `.github/workflows/publish.yml` may run hourly if enabled on GitHub, but its export command now defaults to stored data and sends no competitions requests. It still runs its existing state and secret checks, and fails if there is no usable stored data. This deliberate CLI change avoids silently turning the existing scheduled job into a five-request cycle. No workflow trigger was enabled or changed. On build, test, or validation failure, the previous published site remains available.

Before enabling or starting the workflow, make sure no local or other service is synchronizing with the same Integration code and determine when the last request was sent. The two histories are not shared.

Repository setup:

1. Under **Settings → Secrets and variables → Actions → Secrets**, add `METRIX_INTEGRATION_CODE`.
2. Under **Settings → Secrets and variables → Actions → Variables**, add `HTTP_USER_AGENT`, identifying your site and a public contact. It can appear in public logs; do not put secrets in it.
3. Under **Settings → Pages**, select **GitHub Actions** as the source.
4. The workflow needs restored data containing a successful sync. The **first_run** option only bypasses the state-file check; it does not fetch competitions or create a usable dataset.

Operational details:

- Never add a `pull_request` or `pull_request_target` trigger to this workflow: it handles a secret and must not run pull-request code.
- The workflow uses a GitHub Actions cache for `data/`, including the database and location caches. It sets `STORE_COMMENTS=false`; public-repository caches can be read by other workflows.
- If the cache is missing, the workflow normally stops with `No fetch state`; bypassing the check without a successful stored dataset still fails the export.
- It runs only on `main`, since the cache is branch-specific. Actions cache snapshots are not a reliable distributed lock and cannot coordinate a separate sender.
- GitHub may disable scheduled workflows in a public repository after 60 days without repository activity. Scheduled execution and secrets must be configured on GitHub; the presence of the workflow file alone does not mean it is running.
- The workflow installs fetch dependencies without FastAPI or uvicorn (`uv sync --no-group server`). Actions are pinned to commits.

### Privacy and security

- The public site has no application server, database, login, cookies, or visitor tracking. Its home location is stored in the browser's `localStorage`; a profile saved by older versions is removed automatically.
- The browser contacts the site, OpenStreetMap's tile server, and Nominatim when the user requests an address search. It does not contact Metrix directly. The site's Content Security Policy restricts allowed scripts and connections.
- Non-public Metrix competitions (`Visibility: link-only`) are discarded during parsing, not stored or published. Text from Metrix and Nominatim is escaped before insertion into the page.
- Organizer comments can contain personal details. They are shown only locally; the export excludes them, and the workflow sets `STORE_COMMENTS=false` before caching its database.
- When using a custom domain, verify it in GitHub, enforce HTTPS, and enable two-factor authentication for GitHub and the domain provider.

## Local version

The local version additionally provides driving distances, route lines, and an alternative theme.

### Installation and startup

```sh
uv sync
cp .env.example .env   # on Windows PowerShell: Copy-Item .env.example .env
uv run uvicorn app.main:app --host 127.0.0.1 --port 8765
```

Add your Integration code to `.env`, then open <http://127.0.0.1:8765>.

With `AUTO_SYNC=true` and a configured Integration code, the scheduler checks every five minutes and runs a complete cycle in the configured order (default FI, EE, LV, LT, FR). Cycle starts are at least three hours apart by default and the previous cycle must finish first. Countries are attempted sequentially with a configurable two-second delay after each completion. The refresh button runs the same complete cycle, subject to the same eligibility rules. A failed country keeps its last successful data; it is attempted again in the next cycle.

**The two-second delay is only an application courtesy, not a confirmed Metrix allowance.** Confirm the provider's current policy before live synchronization. Manual refresh, the scheduler, the legacy `run_sync` entry point, explicit static export sync and the publication helper use the same cycle coordinator. Competitions requests require a durable single-use country attempt. See `docs/SYNC_SECURITY_IMPLEMENTATION.md` for recovery and deployment limitations.

If another installation uses the same Integration code, do not synchronize both. `AUTO_SYNC=false` stops only local automatic synchronization; manual refresh and explicit `app.export --sync` can still send requests.

An interrupted batch reservation blocks subsequent fetches until explicitly resolved. First verify that no process is still working on it; back up the database and request history before changing it. Older competitions of unconfirmed country remain separate. A database schema-version change can drop legacy competition and sync tables, so back up before upgrading. The driving cache is retained. Old profile fields are removed from `data/settings.json` when the home location is next changed or deleted.

The local server listens on `127.0.0.1`. It restricts accepted host names and checks the `Origin` of browser writes to reduce DNS-rebinding and cross-origin risks. Another port on the same machine is a different origin.

### Configuration

| Variable | Required | Description |
|---|---|---|
| `METRIX_INTEGRATION_CODE` | For fetching | Personal Metrix Integration code; automatic sync does not start without it. |
| `HTTP_USER_AGENT` | Recommended | Identifies your application and provides a contact to Metrix and Nominatim. |
| `SYNC_CYCLE_INTERVAL_HOURS` | No | Minimum between local complete-cycle starts; default 3. |
| `COUNTRY_REQUEST_DELAY_SECONDS` | No | Delay between completed and next country request; default 2, not a provider limit. |
| `SYNC_COUNTRIES` | No | Ordered, comma-separated supported countries; default `FI,EE,LV,LT,FR`. |
| `AUTO_SYNC` | No | Local automatic scheduler; `true` or `false`, default `false`. Does not block manual fetches. |
| `SYNC_INTERVAL_HOURS` | No | Retained for historical compatibility; does not control coordinated cycles. Use `SYNC_CYCLE_INTERVAL_HOURS`. |
| `BATCH_INTERVAL_HOURS` | No | Deprecated alias for `SYNC_CYCLE_INTERVAL_HOURS` when the new variable is absent. |
| `BATCH_COUNTRY_INTERVAL_S` | No | Deprecated alias for `COUNTRY_REQUEST_DELAY_SECONDS` when the new variable is absent. |
| `WINDOW_MONTHS` | No | Months ahead to fetch; default 6, maximum 11. |
| `DRIVING_ENABLED` | No | Set `false` for straight-line distances without sending home coordinates to the routing service; default `true`. |
| `OSRM_BASE_URL` | No | Routing server; defaults to `https://router.project-osrm.org`. |

`.env` is ignored by Git. Never publish it or the Integration code.

### Driving distances and routes

When a home location is set, the local list and distance filter use driving distance and estimated travel time. Opening a course draws a route from home. The public OSRM service receives home coordinates rounded to approximately 11 metres. Distances are cached for 60 days and route lines for 30 days. If routing fails or no route exists, the application reports the straight-line fallback; an implausible driving distance shorter than the straight-line distance is rejected.

### Optional Linux service and desktop launcher

`contrib/discgolf-dashboard.service` is a `systemd --user` service. It assumes `~/projects/fgkisat`; change `WorkingDirectory` if needed.

```sh
mkdir -p ~/.config/systemd/user
cp contrib/discgolf-dashboard.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user start discgolf-dashboard
systemctl --user stop discgolf-dashboard
```

To create a desktop launcher from the project directory:

```sh
sed "s|@PROJECT_DIR@|$PWD|g" contrib/discgolf-dashboard.desktop > "$(xdg-user-dir DESKTOP)/Frisbeegolfkisat.desktop"
chmod 755 "$(xdg-user-dir DESKTOP)/Frisbeegolfkisat.desktop"
```

To uninstall that optional service and launcher:

```sh
systemctl --user disable --now discgolf-dashboard 2>/dev/null
rm -f ~/.config/systemd/user/discgolf-dashboard.service
rm -f "$(xdg-user-dir DESKTOP)/Frisbeegolfkisat.desktop"
systemctl --user daemon-reload
```

The project directory also contains local configuration, the database, cache, and home location; preserve any data you need before removing it. uv maintains a separate shared package cache.

## Features

### Filters

Filter sections can be expanded or collapsed and their state is remembered in the browser. Date presets include upcoming weekends, the next seven days, months, month weekends, the next three months, and all dates. Preset labels update with the date, but already selected dates remain unchanged. The optional weekends-only filter includes events with any day on a weekend; public holidays are not included. Other filters cover maximum distance, registration status, and duration. Events without information required by an active filter are excluded and counted above the list.

### Map and information panel

A basket marker represents a course, showing its competition count and best registration status by colour. Nearby markers cluster when zoomed out; at zoom level 13 each course has its own marker. Courses less than 100 metres apart share a marker, and course names appear from zoom level 11. Approximate locations are indicated with a dashed outline.

Clicking a course opens its competitions and details, including the Metrix link. On screens up to 1000 pixels wide, the panel uses separate course, competition-list, and competition-detail levels. The browser back gesture returns through those levels; Escape, the close button, or clicking the map closes the panel. Reloading preserves the open panel level.

### Search, tabs, URLs, and themes

The weekly tab identifies events by terms in their names, not by a type supplied by the API. Search filters the competition, series, and weekly lists by name, course, and series; it does not filter the map. URL parameters include `?q=<search>`, `?open=<Metrix-id>`, `?tab=series`, and `?tab=weekly`.

The public site uses the `disc` theme in `static/theme.css`. The local version can switch between that and the original theme.

## Tests

```sh
uv run pytest
```

Tests use fixtures rather than live network calls or the real `.env`. They cover secret handling and non-public competitions, API parsing, protection against empty or incomplete responses, series and rounds, synchronization and storage, export, and frontend behaviour. Country batch, isolation, export, and legacy-browser behaviour also have targeted tests.

`tests/test_js_parity.py` compares browser filtering in `static/core.js` with `app/filters.py` using `tests/parity_vectors.py`; change both implementations together. Node is needed for JavaScript tests and FastAPI for local-server tests; relevant tests are skipped if unavailable.

The parity fixture can be regenerated with `uv run python -m tests.parity_vectors --snapshot data/app.db`. The snapshot anonymizes names, courses, addresses and IDs, shifts coordinates, and replaces comments; dates, registration times, and series structure remain. Run the privacy checks and the tests before committing any generated fixture.

## Data sources and terms

| Data | Source |
|---|---|
| Competitions, dates, venue, registration, series, and local-only comments | Metrix competitions API, using the Integration code |
| Course coordinates | Metrix course registry, fetched at most daily; failed attempts also count |
| Locations not resolved from the registry | Nominatim / OpenStreetMap when there is exactly one suitable place result |
| Local driving distances and routes | OSRM `table` and `route` APIs |

The application uses the Metrix API rather than scraping public pages. Whether the earlier provider guidance permits the proposed multi-country cadence is unconfirmed; verify it before live synchronization. Independent installations and GitHub cache snapshots cannot coordinate, so use one designated sender. Resolve an interrupted reservation only after verifying that no worker is active. The existing GitHub workflow exports stored data without starting a fetch.

Competition data © Disc Golf Metrix and competition organizers. Map and address data © OpenStreetMap contributors. Leaflet is BSD 2-Clause licensed (`static/vendor/leaflet/LICENSE`). The project code is MIT licensed (`LICENSE`); that license does not apply to third-party data or libraries.

## Known limitations

- **API changes:** Metrix is changing its API for the 2027 season. A changed response may require updating `app/metrix/api.py`; failed fetches preserve old data and stale-data warnings apply.
- **Missing information:** the API does not provide divisions and eligibility, maximum player count, SFL details, municipality, or competition type. The site does not infer them.
- **Registration times:** a missing time does not establish whether registration is always open or unavailable. Date-only or timezone-less boundaries are not guessed; status can be unknown around the boundary.
- **Series and rounds:** the application infers series from the parent and child dates. Events spanning at most seven days may be treated as rounds rather than a series. A parent outside the fetch window may be missing, leaving the series recognized by name without a parent link.
- **Locations:** exact course coordinates are preferred. A unique registry-name or Nominatim match is approximate; unresolved events appear in the list without a map location. Nominatim errors stop location lookups for that sync; missing course-registry data can prevent location lookup.
- **Incomplete responses:** a large drop compared with existing events in the same window is rejected to preserve old data. Investigate before taking action; do not casually delete the database, since it also contains scheduling history.
- **Other Metrix events:** practices and meetings listed as competitions may appear. Coordinates outside the selected country's approximate validation area are flagged; distances may be wrong.
- **Map tiles:** OpenStreetMap's public tile service has no availability guarantee and has [usage limits](https://operations.osmfoundation.org/policies/tiles/); a busier site may need another provider.

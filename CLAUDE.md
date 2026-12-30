# ebook-convert-api

HTTP API wrapping Calibre's `ebook-convert` pipeline. Accepts a file upload, returns the converted ebook.

## Stack

- Python 3.14, FastAPI, uv
- Calibre official binary (self-contained) installed to `/opt/calibre/` inside Docker
- Concurrency: `ProcessPoolExecutor` sized by `MAX_CONCURRENT_JOBS`

## Conventions

- **Imports within the `app` package are relative** (e.g. `from ..core import introspector`,
  `from .config import settings`), never absolute `from app...`. Standalone scripts outside the
  package (e.g. `scripts/calibre_introspect.py`, run by `calibre-debug`) keep absolute imports.

## Commands

```sh
# Run production container (builds the image; the option catalog is generated during that build)
poe up

# Run dev container (live-reloads on local file changes via bind-mount)
poe dev
poe dev-exec          # open a shell in the running dev container

# Lint / format / typecheck
poe lint
poe format
poe typecheck

# Tests (integration tests hit a live server at API_BASE_URL, default http://localhost:8000;
# the whole session is skipped if it's unreachable — so run `poe dev`/`poe up` first)
poe test

# Regenerate the option catalog (data/catalog.json)
poe catalog           # uses local Calibre
poe catalog-dev       # uses the dev image's pinned Calibre (run while/after `poe dev`)

# Dependency management
uv add <pkg>          # add a dependency
uv lock --upgrade     # upgrade all deps, regenerate uv.lock
```

## Key files

| File | Purpose |
| ---- | ------- |
| `Dockerfile` | Multi-stage build: install + prune official Calibre binary, build venv with uv, assemble a slim runtime (no uv/build tools, Mesa software-GL stripped); generates the option catalog at build time |
| `scripts/calibre_introspect.py` | Run by `calibre-debug -e` during build; introspects all formats + common pipeline options and writes `data/catalog.json` |
| `data/catalog.json` | Generated option catalog: `input_plugins`/`output_plugins` (per-format options) + `common_options` (shared options grouped by category) |
| `app/config.py` | Settings incl. `max_concurrent_jobs` |
| `app/state.py` | Shared `ProcessPoolExecutor` + `asyncio.Semaphore`; `reset_executor()` rebuilds the pool after a worker crash |
| `app/core/converter.py` | Runs the `ebook-convert` CLI (in an executor worker) as its own process group, with HOME, TMPDIR and its log inside the job dir. Kills the whole group on timeout or when the job dir passes `MAX_WORKSPACE_MB`; returns only the scrubbed tail of the log on failure |
| `app/core/calibre_convert.py` | Run by `calibre-debug -e` in place of `ebook-convert`. Applies `calibre_patches/`, then converts. With `--check-patches` it only tells whether all of them fit the installed Calibre, which the `Dockerfile` runs, so a bump that breaks one fails the build |
| `app/core/calibre_patches/` | Replacements for what is slow in Calibre on a long book, one module each: `pdf` (memory, headers, progress), `compression` (MOBI, AZW3, PDB, TCR, through `native/`), `markup` (RB, PMLZ), `heuristics`, `regex`, `styles`. Runs in Calibre's Python, not ours. The output must stay the same as Calibre's |
| `native/` | The compressors in C, built in a stage of the `Dockerfile` into `/usr/local/lib/libebook_compress.so`. A change needs a new image, also in development |
| `app/core/introspector.py` | Loads `data/catalog.json`, dropping `BLOCKED_INPUT_FORMATS`; derives format lists + per-pair grouped options. Filters out `_HIDDEN_OPTIONS` (so the Debug group and unsafe flags never reach users) and re-types `FILE_OPTIONS` entries to `type: "file"` for the UI/Swagger |
| `app/core/options_builder.py` | Maps a validated `{name: value}` options dict → `ebook-convert` CLI args (each option's `cli_flag` + default; booleans emitted only when they differ from the default). Defines the whole option policy: `BLOCKED_INPUT_FORMATS`, `_DENYLIST` (flags never passed), `FILE_OPTIONS` (exposed as uploads), `TEXT_FILE_OPTIONS` (text Calibre would also read as a path, written to a job file first), `_HIDDEN_OPTIONS` (denylist + Debug group) and `_VALUE_PATTERNS` (`validate_options`) |
| `app/core/options_schema.py` | Builds the `POST /convert` signature from the catalog — one typed form field per option (enum dropdowns for `choice`, `UploadFile` for `FILE_OPTIONS`), skipping `_HIDDEN_OPTIONS`, so Swagger renders rich docs |
| `app/api/convert.py` | `POST /convert` endpoint; exposes each catalog option as a typed multipart form field. Takes a worker slot up front and holds it for the whole job. `_partition_options` splits scalars from file uploads; uploaded `FILE_OPTIONS` files are saved into the job temp dir and their path substituted before building CLI args (a raw path string is rejected) |
| `app/api/ui.py` | Serves `GET /` — a Jinja-rendered single-page UI with `app/static/{styles.css,app.js}` inlined and the format lists injected (no client `fetch("/formats")`) |
| `app/middleware/auth.py` | `AuthMiddleware`: bearer-token check, active when `API_TOKEN` is set, run before the body is read. `PUBLIC_PATHS` lists what stays open |
| `app/middleware/guards.py` | `BodySizeLimitMiddleware` (whole-request size cap, applied before the upload is spooled to disk) and `CrossSiteGuardMiddleware` (refuses browser cross-site writes) |
| `tests/unit/test_option_policy.py` | Tripwire: every free-text catalog option, and every option whose help mentions files, must be classified. Fails after a catalog regeneration that adds one |

## Security invariants

These hold the service together; a change that breaks one is a vulnerability, not a bug.

- A caller's value never reaches Calibre as a path. Path-taking flags are uploads (`FILE_OPTIONS`),
  text-or-path flags are written to a job file first (`TEXT_FILE_OPTIONS`), the rest are denied.
  Some path-taking flags say nothing about files in their help text, so classify by reading
  Calibre's source for the option, not its description.
- Input formats that run code or name other files by path stay in `BLOCKED_INPUT_FORMATS`.
- After a Calibre bump (`CALIBRE_VERSION` in the `Dockerfile`), regenerate the catalog and review
  every option the policy test flags before adding it to a reviewed list.
- Everything a conversion writes stays under the job dir, and the conversion is killed, not
  abandoned, when it runs over its limits.
- Checks that refuse a request (token, cross-site, size) run in middleware, before the body is
  read. A FastAPI dependency runs after the upload is already on disk.
- Only `ConversionError` text goes back to the caller; other exception text is logged.

## CI and releases

Publishing an image and cutting a release are two different events. A push to `main` is never a
release, and `latest` moves only when a version is released.

| Workflow | Trigger | Does |
| -------- | ------- | ---- |
| `ci.yml` | PR, push to `main`, called by the release | `poe check`, unit tests with coverage, then builds the image and runs the integration tests against `compose.yml` |
| `publish-edge.yml` | push to `main` that touches code | publishes `edge` and `sha-<short>` |
| `release.yml` | `v*` tag, or dispatch with a version | checks the version, calls `ci.yml`, publishes `vX.Y.Z`, `vX.Y` and `latest`, creates the GitHub release |
| `build-image.yml` | called by the two above | builds `linux/amd64` and `linux/arm64` on native runners, then joins them under the caller's tags |

- **Cutting a release:** `uv version X.Y.Z`, set the same number in `app/main.py`
  (`tests/unit/test_version.py` fails if they differ), move `[Unreleased]` in `CHANGELOG.md` into
  `## [X.Y.Z] - YYYY-MM-DD`, commit, push, then `git tag vX.Y.Z && git push origin vX.Y.Z`.
  `gh workflow run release.yml -f version=X.Y.Z` does the same and creates the tag itself.
- **`CHANGELOG.md` is the release notes.** `release.yml` fails in its first job when the version
  has no section. Check with `.github/release-notes.sh X.Y.Z`. Add user-visible changes under
  `[Unreleased]` as part of the change that makes them.
- **`.github/version-parts.sh` decides which tags float.** A prerelease (`v0.4.0-rc.1`) publishes
  only its exact tag. There is no bare `v0` tag while the major is 0.
- **Image tags keep the leading `v`**, like the git tags. `vX.Y.Z` is never rebuilt:
  `release.yml` refuses a version whose tag already sits on another commit.
- Build options live in `build-image.yml` only. A called workflow shares its caller's ref, which
  is why `ci.yml` puts the workflow name in its concurrency group.
- Actions are referenced by version tag (`@v7`), not by commit hash.
- Docs that must not drift: the image tags table in `README.md` and the intro of `CHANGELOG.md`.

## Environment variables

| Variable | Default | Notes |
| -------- | ------- | ----- |
| `MAX_CONCURRENT_JOBS` | 2 | Worker process count (`ProcessPoolExecutor` size) |
| `PDF_RENDERERS` | 4 | Files of one PDF rendered at once |
| `CONVERSION_TIMEOUT_SECONDS` | 300 | Per-job timeout; the conversion is killed |
| `MAX_UPLOAD_MB` | 100 | Limit for one whole request body |
| `MAX_WORKSPACE_MB` | 2048 | Disk one job may use while running |
| `API_TOKEN` | unset | When set, the API requires `Authorization: Bearer <token>` |
| `CORS_ORIGINS` | unset | Comma-separated browser origins allowed to call the API |
| `USE_AUTH` | false | Legacy; startup fails if `true` without `API_TOKEN` |

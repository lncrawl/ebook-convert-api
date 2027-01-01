# AGENTS.md

An HTTP API around Calibre's `ebook-convert`: a file goes in, the converted e-book comes out. Python 3.14, FastAPI, uv. The
official Calibre is in `/opt/calibre/` of the Docker image.

## Commands

```sh
poe dev               # the container, which reloads on a change. poe dev-exec opens a shell in it
poe up                # the production container
poe check             # lint, format and types. Run it before you finish
poe test              # the integration tests need a running server (API_BASE_URL), and are skipped without one
poe catalog-dev       # regenerate data/catalog.json with the Calibre of the image (poe catalog: with the local one)
```

## Where things are

| Path                         | What to know                                                                          |
| ---------------------------- | ------------------------------------------------------------------------------------- |
| `app/api/convert.py`         | `POST /convert`. Takes a worker slot first, and holds it for the whole job            |
| `app/core/converter.py`      | Runs the conversion in a process group of its own, and kills the group over a limit   |
| `app/core/options_builder.py` | **The whole policy for options**: which are blocked, denied, uploads or hidden       |
| `app/core/options_schema.py` | Makes a form field of each option in the catalog                                      |
| `app/core/introspector.py`   | Reads `data/catalog.json`, which `scripts/calibre_introspect.py` generates in the build |
| `app/core/calibre_patches/`  | Faster parts for Calibre, started by `calibre_convert.py`. They run in Calibre's Python, and the output must stay the same |
| `native/`                    | Compressors in C. A change needs a new image, in development too                      |
| `app/state.py`               | The worker pool. `reset_executor()` rebuilds it after a crash                         |
| `app/middleware/`            | The token, the size limit, and refusing other sites                                   |
| `app/api/ui.py`              | The page at `/`, with `app/static/` inlined                                           |
| `app/config.py`              | The settings. `README.md` explains each                                               |

Imports inside `app` are relative. Scripts outside of it use absolute ones.

## Security: breaking one of these is a vulnerability

- **A value of the caller never reaches Calibre as a path.** An option that takes a path is an upload (`FILE_OPTIONS`), one that
  takes a text or a path is written to a file first (`TEXT_FILE_OPTIONS`), and the rest are denied. Some say nothing about files in
  their help, so read the source of Calibre for the option.
- Input formats that run code or name other files stay in `BLOCKED_INPUT_FORMATS`.
- After a new `CALIBRE_VERSION` in the `Dockerfile`, regenerate the catalog, and review every option that
  `tests/unit/test_option_policy.py` names before you add it to a list.
- What a conversion writes stays in the folder of its job. Over a limit it is killed, not left alone.
- What refuses a request (token, other site, size) is middleware, and runs before the body is read.
- Only the text of a `ConversionError` goes to the caller. Everything else is logged.

## Releases

A push to `main` publishes `edge`. Only a version moves `latest`.

1. `uv version X.Y.Z`, and the same number in `app/main.py`.
2. Move `[Unreleased]` in `CHANGELOG.md` to `## [X.Y.Z] - YYYY-MM-DD`. Check it with `.github/release-notes.sh X.Y.Z`.
3. Commit, push, then `gh workflow run release.yml -f version=X.Y.Z`, or push the tag `vX.Y.Z`.

- What users notice goes under `[Unreleased]` in the same change.
- Image tags keep the `v`, and `vX.Y.Z` is never built again. A prerelease publishes only its own tag
  (`.github/version-parts.sh`).
- How the image is built is in `build-image.yml` only. `ci.yml` has the name of the workflow in its concurrency group, because a
  called workflow shares the ref of its caller.
- Actions are named by version tag, not by commit hash.
- The table of image tags in `README.md` and the intro of `CHANGELOG.md` have to stay true.

<div align="center">

# ebook-convert-api

**Calibre's `ebook-convert` as an HTTP API.**<br>
Upload a file, get the converted ebook back.

[![Release](https://img.shields.io/github/v/release/lncrawl/ebook-convert-api?label=release&sort=semver)](https://github.com/lncrawl/ebook-convert-api/releases)
[![CI](https://github.com/lncrawl/ebook-convert-api/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/lncrawl/ebook-convert-api/actions/workflows/ci.yml)
[![Publish edge](https://github.com/lncrawl/ebook-convert-api/actions/workflows/publish-edge.yml/badge.svg)](https://github.com/lncrawl/ebook-convert-api/actions/workflows/publish-edge.yml)
[![codecov](https://codecov.io/gh/lncrawl/ebook-convert-api/graph/badge.svg?token=GE91YGCUUU)](https://codecov.io/gh/lncrawl/ebook-convert-api)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue)](LICENSE)

[Quick start](#quick-start) |
[Web UI](#web-ui) |
[Examples](#examples) |
[API](#api-reference) |
[Options](#conversion-options) |
[Configuration](#configuration) |
[Security](#security) |
[Development](#development)

<br>

<a href="#web-ui"><img src="docs/web-ui.png" width="900" alt="The built-in web UI: an EPUB chosen for conversion to PDF, a few options set, and the matching cURL request ready to copy"></a>

</div>

---

A small Docker service that wraps
[Calibre's `ebook-convert`](https://manual.calibre-ebook.com/generated/en/ebook-convert.html)
pipeline. The image ships the official Calibre binary, so there is nothing to install or build:
run the container, send a file, receive the result.

## Highlights

- **44 input and 20 output formats.** EPUB, MOBI, AZW3, PDF, DOCX, FB2, comic archives and more.
- **Every Calibre option, typed.** Each conversion option is its own form field with a type, a
  default and help text, so mistakes are caught before Calibre runs.
- **Web UI and interactive docs included.** Try a conversion in the browser and copy the matching
  request as cURL, Python, JavaScript or Go.
- **Bounded by default.** Every conversion has a time, size and disk limit and is killed when it
  passes one. A shared token is one environment variable away.
- **One container.** Runs as a non-root user on `linux/amd64` and `linux/arm64`.

## Quick start

**1. Run the service**

```sh
docker run -p 127.0.0.1:8000:8000 --cpus=2 --memory=3g \
  --cap-drop ALL --security-opt no-new-privileges \
  ghcr.io/lncrawl/ebook-convert-api:latest
```

**2. Convert a book**

```sh
curl -F "file=@book.epub" -F "output_format=mobi" \
  http://localhost:8000/convert --output book.mobi
```

**3. Or use the browser:** open <http://localhost:8000>.

> [!IMPORTANT]
> The command above publishes the service on your own machine only. Read [Security](#security)
> before making it reachable from anywhere else.

<details>
<summary><b>Docker Compose</b></summary>

<br>

```yaml
services:
  ebook-convert:
    image: ghcr.io/lncrawl/ebook-convert-api:latest
    restart: unless-stopped
    ports:
      - "127.0.0.1:8000:8000"
    environment:
      MAX_CONCURRENT_JOBS: "2"
    cap_drop:
      - ALL
    security_opt:
      - no-new-privileges:true
    deploy:
      resources:
        limits:
          cpus: "2"
          memory: 3g
```

</details>

<details>
<summary><b>Image tags</b></summary>

<br>

| Tag           | Points at                                                                    |
| ------------- | ---------------------------------------------------------------------------- |
| `vX.Y.Z`      | One release. It never moves, so use this in production.                      |
| `vX.Y`        | The newest patch release of that line. Published from `v0.3.1` on.           |
| `latest`      | The newest release.                                                          |
| `edge`        | The newest build of the `main` branch. Not a release, and it may be broken.  |
| `sha-<short>` | The build of one commit on `main`.                                           |

What changed in each release is in the [changelog](CHANGELOG.md).

</details>

## Web UI

The service comes with two pages:

| Page    | What it is for                                                                             |
| ------- | ------------------------------------------------------------------------------------------ |
| `/`     | Pick a file and a target format, set options from a searchable list, convert and download. |
| `/docs` | Interactive API reference (Swagger) with every option as a typed field.                    |

The page at `/` also writes the request you built as a cURL, Python, JavaScript or Go snippet, so
you can move from trying a conversion to scripting it in one copy.

## Examples

**With conversion options.** Each option is its own form field:

```sh
curl \
  -F "file=@book.epub" \
  -F "output_format=epub" \
  -F "base_font_size=12" \
  -F "margin_top=36" \
  -F "embed_all_fonts=true" \
  http://localhost:8000/convert --output book-restyled.epub
```

**With a cover.** Options that take a file are sent as uploads:

```sh
curl \
  -F "file=@book.epub" \
  -F "output_format=epub" \
  -F "cover=@cover.jpg" \
  http://localhost:8000/convert --output book.epub
```

**With a token**, when the server sets `API_TOKEN`:

```sh
curl -H "Authorization: Bearer $API_TOKEN" \
  -F "file=@book.epub" -F "output_format=pdf" \
  http://localhost:8000/convert --output book.pdf
```

<details>
<summary><b>Python</b></summary>

<br>

```python
import requests

with open("book.epub", "rb") as book:
    resp = requests.post(
        "http://localhost:8000/convert",
        files={"file": book},
        data={"output_format": "mobi", "base_font_size": "12"},
    )

resp.raise_for_status()
with open("book.mobi", "wb") as out:
    out.write(resp.content)
```

</details>

## API reference

| Method | Path                                  | Purpose                                         |
| ------ | ------------------------------------- | ----------------------------------------------- |
| `POST` | `/convert`                            | Convert a file.                                 |
| `GET`  | `/progress/{progress_id}`             | Tell how far a running conversion is.           |
| `GET`  | `/formats`                            | List the supported input and output formats.    |
| `GET`  | `/formats/{in_fmt}/{out_fmt}/options` | List the options valid for one conversion.      |
| `GET`  | `/health`                             | Service status and Calibre version.             |
| `GET`  | `/ready`                              | Readiness probe for Docker and Kubernetes.      |

### `POST /convert`

Converts a file. The request blocks until the conversion is done, then the result is streamed
back and the server's copy is removed.

**Request:** `multipart/form-data`

| Field           | Type   | Required | Description                                                                         |
| --------------- | ------ | -------- | ----------------------------------------------------------------------------------- |
| `file`          | upload | yes      | Input ebook. The format is detected from the filename extension.                    |
| `output_format` | enum   | yes      | Target format: `epub`, `mobi`, `azw3`, `pdf`, ...                                   |
| _option fields_ | varies | no       | One typed field per Calibre option. See [Conversion options](#conversion-options).  |

**Response:** the converted file, with `Content-Disposition: attachment`. The `oeb` format is a
folder of files, so it is returned as a ZIP.

| Status | Meaning                                                           |
| ------ | ----------------------------------------------------------------- |
| `200`  | Converted file.                                                   |
| `400`  | Conversion failed. The body carries Calibre's error message.      |
| `401`  | Missing or wrong token (only when `API_TOKEN` is set).            |
| `403`  | Browser request from a site not listed in `CORS_ORIGINS`.         |
| `413`  | Request is larger than `MAX_UPLOAD_MB`.                           |
| `422`  | Invalid `output_format`, or an option with a bad value.           |
| `503`  | All workers are busy. Retry after a moment.                       |
| `504`  | Conversion timed out and was killed.                              |

### `GET /progress/{progress_id}`

Tells how far a conversion is. Choose a random id of 8 to 64 letters, digits, `-` or `_`, start the
conversion with `POST /convert?progress_id=<id>`, and ask from a second connection while it runs.

```json
{ "percent": 74, "message": "Rendered 151 of 754 files" }
```

It answers `404` before the upload has arrived and after the conversion has ended.

### `GET /formats`

Returns the supported input and output formats.

```json
{
  "input_formats": ["azw", "epub", "fb2", "mobi", "pdf", "..."],
  "output_formats": ["azw3", "epub", "mobi", "pdf", "..."]
}
```

<details>
<summary><b>Full list for Calibre 9.9.0</b></summary>

<br>

**Input (44):** `azw` `azw3` `azw4` `cb7` `cbc` `cbr` `cbz` `chm` `djv` `djvu` `docm` `docx`
`epub` `fb2` `fbz` `htm` `html` `htmlz` `kepub` `lit` `lrf` `markdown` `md` `mobi` `odt` `pdb`
`pdf` `pml` `pmlz` `pobi` `prc` `rb` `rtf` `shtm` `shtml` `snb` `tcr` `text` `textile` `txt`
`txtz` `updb` `xhtm` `xhtml`

**Output (20):** `azw3` `docx` `epub` `fb2` `htmlz` `kepub` `lit` `lrf` `mobi` `oeb` `pdb` `pdf`
`pmlz` `rb` `rtf` `snb` `tcr` `txt` `txtz` `zip`

</details>

### `GET /formats/{in_fmt}/{out_fmt}/options`

Returns every option valid for that conversion, grouped by category. Use it to build a UI or to
look up option names, types, defaults and allowed values. Responds `404` if either format is not
supported.

```json
[
  {
    "group": "Look & Feel",
    "options": [
      {
        "name": "base_font_size",
        "cli_flag": "--base-font-size",
        "help": "The base font size in pts...",
        "type": "float",
        "default": 0,
        "choices": null
      }
    ]
  }
]
```

| Field   | Values                                                                                     |
| ------- | ------------------------------------------------------------------------------------------ |
| `group` | `Input`, `Look & Feel`, `Structure Detection`, `Table of Contents`, `Heuristic Processing`, `Search & Replace`, `Metadata`, `General`, `Output` |
| `type`  | `str`, `int`, `float`, `bool`, `choice`, or `file` (an upload, see [File options](#file-options)) |

Options that are [not available](#not-available) are never included.

### `GET /health`

```json
{
  "status": "ok",
  "calibre_version": "9.9.0",
  "max_concurrent_jobs": 2
}
```

### `GET /ready`

Lightweight readiness probe. Returns `{"status": "ready"}`.

## Conversion options

Every Calibre conversion option is its own **typed** form field on `POST /convert`. All of them
are optional: leave a field out and Calibre's own default applies.

The form lists the options of all formats together. Only those valid for the chosen input and
output pair are applied, and any others you send are ignored. To see the exact set for a pair,
call [`GET /formats/{in_fmt}/{out_fmt}/options`](#get-formatsin_fmtout_fmtoptions).

### File options

A few options take a **file** rather than a value. Send them as extra file fields. The server
keeps the upload for the length of the job and gives Calibre its path.

| Option                                             | Applies to       | Upload                                                |
| -------------------------------------------------- | ---------------- | ----------------------------------------------------- |
| `cover`                                            | every conversion | The cover image.                                      |
| `search_replace`                                   | every conversion | Text file of alternating regex and replacement lines. |
| `transform_css_rules`, `transform_html_rules`      | every conversion | Rules file, as exported by the Calibre GUI.           |
| `template_css`, `template_html`, `template_html_index` | `zip` output  | Templates for the HTML output.                        |

A path on the server is never accepted for these. Sending one as text returns `422`.

> [!NOTE]
> `extra_css` stays a text field. Calibre reads that flag as "CSS, or the path of a CSS file",
> so the server writes your text to a file of its own and passes that. Whatever you send is only
> ever used as CSS.

### Not available

Some of what `ebook-convert` can do is switched off, because a caller must never be able to make
the server run code, or read or write its own files.

| Switched off                                 | Reason                                                              |
| -------------------------------------------- | ------------------------------------------------------------------- |
| Input formats `recipe`, `downloaded_recipe`  | A recipe is a Python program that Calibre runs.                     |
| Input format `opf`                           | It lists other files by path, which an upload cannot bring along.   |
| `--debug-pipeline`, `--extract-to`           | They write to a directory on the server.                            |
| `--allow-local-files-outside-root`           | It lets an HTML input pull in any file on the server.               |
| `--read-metadata-from-opf`                   | An OPF names other files by path. Use the metadata options instead. |
| `--verbose`                                  | Server-side diagnostics, of no use through an API.                  |

`markdown_extensions` is available, but takes only plain built-in extension names such as
`footnotes, tables`.

None of these are listed by the API. If sent, they are ignored or refused with `400` or `422`.

## Configuration

All settings are environment variables, and all are optional.

| Variable                     | Default | Description                                                                         |
| ---------------------------- | ------- | ----------------------------------------------------------------------------------- |
| `MAX_CONCURRENT_JOBS`        | `2`     | Number of conversions that run at once.                                             |
| `PDF_RENDERERS`              | `4`     | Files of one PDF that are rendered at once. Each takes about 90 MB.                 |
| `CONVERSION_TIMEOUT_SECONDS` | `300`   | Time limit for one conversion. It is killed and `504` is returned.                  |
| `MAX_UPLOAD_MB`              | `100`   | Size limit for one whole request: the input file plus any option uploads.           |
| `MAX_WORKSPACE_MB`           | `2048`  | Disk one conversion may use. It is killed and `400` is returned.                    |
| `API_TOKEN`                  | _unset_ | Shared secret. When set, the API requires `Authorization: Bearer <token>`.          |
| `CORS_ORIGINS`               | _unset_ | Comma-separated origins allowed to call the API from a browser. `*` allows any.     |

> [!TIP]
> **Sizing.** `MAX_CONCURRENT_JOBS` is the number of worker processes. Match it to the CPUs you
> give the container and to the memory a conversion needs. PDF output is the heaviest, at roughly
> 350 to 550 MB per job, so `--cpus=4 --memory=3g` comfortably runs `MAX_CONCURRENT_JOBS=4`.
> A very long book needs more: one of 740 chapters and 11,000 pages takes about 1.3 GB for its PDF,
> and 300 to 650 MB for the other formats.

`USE_AUTH=true` from older versions is still read. The service refuses to start with it unless
`API_TOKEN` is also set, so authentication can no longer be on in name only.

## Security

> [!WARNING]
> The service converts documents from whoever can reach it, using Calibre, a large program that
> was not written to face untrusted input. Treat reaching the port as permission to run
> conversions, and there is no authentication unless you set `API_TOKEN`.

### Limit who can reach it

Pick one:

- **Keep it private.** Publish the port on `127.0.0.1` only, as the examples here do. Inside a
  Compose stack, do not publish it at all and let the other services use `http://<service>:8000`.
- **Require a token.** Set `API_TOKEN` and send it with every request:

  ```sh
  docker run -p 8000:8000 -e API_TOKEN="$(openssl rand -hex 32)" \
    ghcr.io/lncrawl/ebook-convert-api:latest
  ```

With a token set, everything needs it except:

| Open path           | Why                                                              |
| ------------------- | ---------------------------------------------------------------- |
| `/ready`, `/health` | So health probes keep working.                                   |
| `/`                 | The page asks for the token and sends it from the browser.       |
| `/docs`             | The API reference. Use its Authorize button to try requests.     |

The token is checked before any of the upload is read. It travels in a header, so put TLS in
front of the service if requests cross a network you do not control.

### Browsers

No other site may call the API from a browser unless its origin is listed in `CORS_ORIGINS`.
Cross-site form posts are refused as well, so a web page cannot use a visitor's browser to reach
a converter running on their machine or network.

### What the service enforces

- The request size limit applies before the upload is stored, and counts the whole request.
- A conversion runs in its own process group, with its home, scratch space and log inside the
  job's temporary directory. When it passes `CONVERSION_TIMEOUT_SECONDS` or `MAX_WORKSPACE_MB` it
  is killed together with any helper it started, and the directory is removed.
- No more jobs than `MAX_CONCURRENT_JOBS` hold files on disk at once.
- The format and option restrictions listed under [Not available](#not-available).
- A failed conversion returns the last 8 KB of Calibre's message, without server paths. Any other
  error is logged and answered with a generic `500`.

### What only the deployment can do

PDF output renders the document in Calibre's bundled browser engine, which cannot use its own
sandbox inside an ordinary container, and Calibre's format parsers are a large attack surface.
The image runs as a non-root user that cannot modify the application, but the container is the
real boundary:

- Drop capabilities and privilege escalation, and set memory, CPU and process limits:
  `--cap-drop ALL --security-opt no-new-privileges`.
- Give it a network of its own, with no route to databases or other internal services, and no
  outbound access if you can (`internal: true` in Compose).
- Do not mount anything into it.

Calibre is pinned in the `Dockerfile` as `CALIBRE_VERSION`. Bump it deliberately to pick up
Calibre's own fixes, and regenerate the option catalog when you do.

## Development

The service always runs inside Docker. You need Docker, [`uv`](https://docs.astral.sh/uv/) and
[`poethepoet`](https://github.com/nat-n/poethepoet).

```sh
uv sync      # install the tooling
poe dev      # start the dev container on http://localhost:8000
```

`poe dev` mounts `./app` into the container and reloads the server on every edit, so there is no
need to rebuild the image while you work.

| Command           | What it does                                                               |
| ----------------- | -------------------------------------------------------------------------- |
| `poe dev`         | Run the dev container with live reload.                                    |
| `poe dev-exec`    | Open a shell in the running dev container.                                 |
| `poe up`          | Build and run the production image.                                        |
| `poe check`       | Lint, format check and type check.                                         |
| `poe fix`         | Fix lint issues and format in place.                                       |
| `poe test-unit`   | Unit tests. No server or Calibre needed.                                   |
| `poe test-int`    | Integration tests against a running server (start `poe dev` or `poe up`).  |
| `poe test`        | Both.                                                                      |
| `poe catalog-dev` | Regenerate `data/catalog.json` from the dev image's Calibre.               |
| `poe catalog`     | The same, from a Calibre installed on your machine.                        |

Integration tests use the server at `API_BASE_URL` (default `http://localhost:8000`) and are
skipped when it cannot be reached.

<details>
<summary><b>How it works</b></summary>

<br>

When the image is built, a script run inside Calibre writes every input format, output format
and conversion option to `data/catalog.json`. The service builds its `/convert` form, its
documentation and its validation from that file, which is why each option arrives typed.

A request takes a worker slot, stores its upload in a temporary directory of its own, and runs
`ebook-convert` there in a separate process. The result is streamed back and the directory is
removed.

```text
app/
  api/          HTTP endpoints: convert, formats, health, web UI
  core/         option catalog, option policy, the ebook-convert runner
  middleware/   token check, request size limit, cross-site guard
  static/       web UI script and styles
  templates/    web UI page
scripts/        catalog generator, run inside Calibre
data/           generated option catalog
tests/          unit and integration tests
```

</details>

<details>
<summary><b>Dependencies</b></summary>

<br>

```sh
uv add <package>      # add a dependency
uv lock               # refresh the lockfile after editing pyproject.toml
uv lock --upgrade     # upgrade everything
```

</details>

<details>
<summary><b>Releasing</b></summary>

<br>

A push to `main` runs the checks and publishes the `edge` image. A release is a separate,
deliberate step:

1. Set the new version: `uv version X.Y.Z`, and the same number in `app/main.py`.
2. In [`CHANGELOG.md`](CHANGELOG.md), move what is under `[Unreleased]` into a new
   `## [X.Y.Z] - YYYY-MM-DD` section.
3. Commit and push, then tag that commit:

   ```sh
   git tag vX.Y.Z
   git push origin vX.Y.Z
   ```

The Release workflow refuses a tag that does not match `pyproject.toml` or has no changelog
section. It then runs every test, publishes the `vX.Y.Z`, `vX.Y` and `latest` images, and creates
the GitHub release with that section as its notes.

</details>

## License

[Apache 2.0](LICENSE)

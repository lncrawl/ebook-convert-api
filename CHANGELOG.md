# Changelog

All notable changes are documented here. The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

`ghcr.io/lncrawl/ebook-convert-api:latest` is the newest release below, and `:edge` is the tip of `main`. The README lists [what each image tag means](README.md#quick-start).

## [Unreleased]

## [0.4.0] - 2026-12-30

### Added

- **`GET /progress/{progress_id}` tells how far a conversion is.** Choose the id yourself and send it as `POST /convert?progress_id=<id>`. For PDF it counts the rendered files.
- `PDF_RENDERERS` sets how many files of a PDF are rendered at once, 4 by default. Calibre took one per CPU of the machine, whatever the container was allowed to use.

### Fixed

- **PDF output takes far less memory on a long book.** The renderer kept about 13 MB of every chapter, so 100 chapters took 2 GB, and a long book filled the memory and then only swapped until the time limit. The renderer now stays under 500 MB, and a whole conversion of 740 chapters takes about 1.3 GB.
- **PDF output is faster, and a long book finishes.** Calibre waits a second before it prints each file, which is skipped for books without maths or fonts of their own. It also laid out the headers of all pages as one document, and read the table of contents again for every chapter to hyphenate it. Both took minutes for a book of 700 chapters.
- **The other formats are faster as well**, with the same output. MOBI, AZW3, PDB, RB and TCR gain the most on a long book, and PMLZ and TCR no longer take many times the time limit. TCR files are also smaller.

## [0.3.1] - 2026-12-27

### Fixed

- **`docker compose up` works again with the `compose.yml` in this repository.** In 0.3.0 Compose refused the file, because the process limit was set in a place it does not accept next to the memory and CPU limits. The published image was not affected.

### Changed

- **`latest` is now the newest release.** It used to move with every push to `main`. That build is published as `edge` now, together with a `sha-<short>` tag for the exact commit.
- **The `main` image tag and the full-SHA tags are no longer updated.** Use `edge` and `sha-<short>` instead.
- A release also publishes a `vX.Y` tag that follows the newest patch release of that line.
- Releases are cut from this file: a version without a section here cannot be released, and its section becomes the release notes.

## [0.3.0] - 2026-12-27

### Security

- **Recipes can no longer be run.** The `recipe` and `downloaded_recipe` input formats are refused, because a recipe is a Python program that Calibre runs. The `opf` input format is refused as well, because it names other files by path.
- **Text from a caller is never read as a path on the server.** `extra_css` is written to a file of its own before Calibre sees it. The HTML output templates (`template_css`, `template_html`, `template_html_index`) are uploads now. `markdown_extensions` takes only plain extension names. `--allow-local-files-outside-root` and `--read-metadata-from-opf` are switched off. **If you sent a server path in any of these, send the content or upload the file instead.**
- **`API_TOKEN` adds bearer-token authentication.** The token is checked before any of the upload is read. `USE_AUTH=true` without a token now stops the service at startup, where it used to run open.
- **Other websites can no longer call the API through a visitor's browser.** CORS is off unless `CORS_ORIGINS` lists an origin, and cross-site form posts are refused. **If a page on another origin calls the API, add that origin to `CORS_ORIGINS`.**
- **A conversion that passes its time limit is killed**, together with every helper it started. It used to keep running after the request had failed.
- **A conversion is killed when it fills the disk.** The new `MAX_WORKSPACE_MB` limits what one job may write, 2048 MB by default.
- **`MAX_UPLOAD_MB` covers the whole request**, the input file plus any option uploads, and is applied before anything is stored. **If you send a large cover or rules file next to a book close to the limit, raise it.**
- **Errors no longer show server paths.** A failed conversion returns the end of Calibre's message with the job directory removed. Any other error is logged and answered with a generic `500`.
- **The image keeps its code read-only.** The application is owned by root and the service runs as a user that cannot change it.
- **The Compose files publish the port on `127.0.0.1` only**, drop all capabilities and forbid privilege escalation.
- The web UI no longer inserts server data into the page as HTML.

### Added

- The web UI asks for the token when the server requires one, and adds it to the generated snippets.

### Changed

- **Calibre is pinned to 9.9.0.** A new Calibre no longer arrives with a rebuild. Bump `CALIBRE_VERSION` in the `Dockerfile` to move.
- A request takes a worker before its upload is stored and holds it until the response is sent, so no more jobs than `MAX_CONCURRENT_JOBS` keep files on disk at once. A busy server answers `503` before it reads the upload.
- All dependencies are upgraded.
- The README is rewritten, with a screenshot of the web UI.

## [0.2.0] - 2026-06-21

### Added

- **Options that take a file can be used, as uploads.** `cover`, `read_metadata_from_opf`, `search_replace`, `transform_css_rules` and `transform_html_rules` were not available before, because they take a path. Send the file itself as a form field and the server gives Calibre its own copy.
- The web UI writes the request as a Go snippet too.

### Changed

- Options that write to a directory on the server, and the debug options, are no longer listed in the API reference or the web UI.

## [0.1.1] - 2026-06-20

### Changed

- A version tag now publishes an image under its own name, such as `v0.1.1`.
- The README describes the image tags and shows the coverage badge.

## [0.1.0] - 2026-06-20

First release.

### Added

- `POST /convert`: upload a file and get the converted ebook back. Every Calibre conversion option is a typed form field, generated from the Calibre version in the image.
- `GET /formats` and `GET /formats/{in_fmt}/{out_fmt}/options` to list the formats and the options valid for a conversion.
- `GET /health` and `GET /ready` for monitoring and probes.
- A web UI at `/` to try a conversion and copy the matching request, and an interactive API reference at `/docs`.
- Limits on concurrent conversions, conversion time and upload size.
- A Docker image for `linux/amd64` and `linux/arm64` that ships the official Calibre build and runs as a non-root user.

[Unreleased]: https://github.com/lncrawl/ebook-convert-api/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/lncrawl/ebook-convert-api/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/lncrawl/ebook-convert-api/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/lncrawl/ebook-convert-api/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/lncrawl/ebook-convert-api/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/lncrawl/ebook-convert-api/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/lncrawl/ebook-convert-api/releases/tag/v0.1.0

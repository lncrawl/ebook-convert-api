"""PDF output in bounded memory.

Calibre renders every HTML file of a book in a few Chromium pages. Such a page keeps about 13 MB
of each file it has shown until its process ends, so a book of 100 chapters took 2 GB and one of
700 only ever swapped. Fewer pages at once do not help, because each then keeps more.

Five things are changed here:

- a page is replaced after a few files, which gives its memory back;
- the pause of a second before each file is printed is cut, unless the book has something that is
  still being drawn after it has loaded, which is maths or a font of its own;
- the headers and footers are rendered a hundred pages at a time. Calibre puts those of the whole
  book in one file, which one page of Chromium lays out for minutes once there are thousands;
- the details of the book are read once to hyphenate it, not again for every file, which took
  two minutes for 700 chapters;
- the progress is told file by file, where Calibre is silent from 70% to 90%.
"""

from __future__ import annotations

import copy
import os
from typing import Any

# Files that a page renders before a new one takes over. At 5, four pages stay under 500 MB
# together, and starting the new one is not yet noticeable.
_FILES_PER_PAGE = 5

# Seconds between a file being loaded and it being printed, where Calibre waits 1.
_SETTLE_SECONDS = 0.05

# Book pages whose headers and footers are rendered as one file.
_HEADERS_PER_FILE = 100

# What a round of rendering stands for in Calibre's own percentages.
_BOOK = (70, 90, "Rendered {} of {} files")
_HEADERS = (93, 96, "Rendered headers and footers, part {} of {}")


def _needs_to_settle(container: Any, has_maths: Any) -> bool:
    """`has_maths` tells it for each file by name, or is None for the headers."""
    if any((has_maths or {}).values()):
        return True
    return any(
        "font" in (mime or "") or name.lower().endswith((".ttf", ".otf", ".woff", ".woff2"))
        for name, mime in container.mime_map.items()
    )


def _split_headers(container: Any, jobs: Any) -> Any:
    """The same work in jobs of a hundred pages each, or None if these are not the headers.

    Calibre gives every page of the book a <div> of its own there, as high as the page and with the
    id p1, p2 and so on.
    """
    if len(jobs) != 1:
        return None
    url, page_layout, name = jobs[0]
    root = container.parsed(name)
    body = list(root.iterchildren("*"))[-1]
    pages = list(body)
    if not pages or any(page.get("id") != f"p{n}" for n, page in enumerate(pages, 1)):
        return None
    if len(pages) <= _HEADERS_PER_FILE:
        return jobs
    parts = []
    for first in range(0, len(pages), _HEADERS_PER_FILE):
        del body[:]
        body.extend(pages[first : first + _HEADERS_PER_FILE])
        part = container.add_file(name, b"", modify_name_if_needed=True)
        container.replace(part, copy.deepcopy(root))
        parts.append((url[: -len(name)] + part, page_layout, part))
    container.commit(keep_parsed=True)
    return parts


def apply() -> None:
    renderers = max(1, int(os.environ.get("PDF_RENDERERS") or 4))
    import calibre
    from calibre.ebooks.oeb.polish import hyphenation
    from calibre.ebooks.oeb.polish.container import Container
    from calibre.ebooks.pdf import html_writer

    manager, page = html_writer.RenderManager, html_writer.Renderer
    init = manager.__init__
    assign_work = manager.assign_work
    convert_html_files = manager.convert_html_files
    work_done = manager.work_done
    convert_html_file = page.convert_html_file
    add_soft_hyphens = hyphenation.add_soft_hyphens
    book_details = Container.__dict__["mi"]
    _ = manager.create_worker, calibre._ncpus

    def patched_init(self: Any, opts: Any, log: Any, container: Any) -> None:
        init(self, opts, log, container)
        self.max_workers = min(renderers, self.max_workers)
        self.book = container
        self.stage = None
        self.first_round = True

    def patched_convert_html_files(
        self: Any,
        jobs: Any,
        settle_time: float = 0,
        wait_for_title: Any = None,
        has_maths: Any = None,
    ) -> Any:
        if not wait_for_title and not _needs_to_settle(self.book, has_maths):
            settle_time = min(settle_time, _SETTLE_SECONDS)
        parts = None if self.first_round else _split_headers(self.book, jobs)
        self.stage = _BOOK if self.first_round else _HEADERS if parts else None
        self.first_round = False
        results = convert_html_files(
            self,
            parts or jobs,
            settle_time=settle_time,
            wait_for_title=wait_for_title,
            has_maths=has_maths,
        )
        if parts and parts is not jobs:
            results = {jobs[0][2]: _join([results[name] for _, _, name in parts])}
        return results

    def _join(parts: Any) -> Any:
        failed = [part for part in parts if not isinstance(part, bytes)]
        if failed:
            return failed[0]  # Calibre's message about it, which ends the conversion
        doc = html_writer.data_as_pdf_doc(parts[0])
        for part in parts[1:]:
            doc.append(html_writer.data_as_pdf_doc(part))
        return doc.write()

    def patched_convert_html_file(self: Any, *args: Any, **kwargs: Any) -> Any:
        self.files_rendered = getattr(self, "files_rendered", 0) + 1
        return convert_html_file(self, *args, **kwargs)

    def patched_assign_work(self: Any) -> Any:
        for worker in list(self.workers):
            if not worker.working and getattr(worker, "files_rendered", 0) >= _FILES_PER_PAGE:
                self.workers.remove(worker)
                worker.deleteLater()  # not now: this can be running in a signal of that page
                self.create_worker()
        return assign_work(self)

    def patched_work_done(self: Any, worker: Any, result: Any) -> Any:
        if self.stage:
            first, last, text = self.stage
            done = self.render_count + 1
            percent = first + (last - first) * done // max(1, self.total_count)
            print(f"{percent}% {text.format(done, self.total_count)}", flush=True)
        return work_done(self, worker, result)

    def patched_add_soft_hyphens(container: Any, report: Any = None) -> Any:
        # Asked for the language at every file, and reads the whole table of contents each time.
        details = container.mi
        Container.mi = details
        try:
            return add_soft_hyphens(container, report)
        finally:
            Container.mi = book_details

    manager.__init__ = patched_init
    manager.convert_html_files = patched_convert_html_files
    manager.assign_work = patched_assign_work
    manager.work_done = patched_work_done
    page.convert_html_file = patched_convert_html_file
    hyphenation.add_soft_hyphens = patched_add_soft_hyphens

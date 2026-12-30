"""`ebook-convert`, with Calibre's slow spots replaced. Run by `calibre-debug -e`, not imported.

Each module of `calibre_patches` changes one part of Calibre. They reach into it, and the Dockerfile
pins its version. One that no longer fits after a bump is left out, and that part runs as Calibre
ships it. So that this does not go unnoticed, `--check-patches` fails then, and the Dockerfile runs
it: the image does not build.
"""

from __future__ import annotations

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    from calibre_patches import compression, heuristics, markup, pdf, styles

    sys.path.pop(0)
    checking = sys.argv[1:] == ["--check-patches"]
    unfit = 0
    for module in (compression, heuristics, markup, pdf, styles):
        try:
            module.apply()
        except Exception as error:
            unfit += 1
            print(f"{module.__name__} does not fit this Calibre: {error!r}", flush=True)
    if checking:
        sys.exit(1 if unfit else 0)

    from calibre.ebooks.conversion.cli import main

    sys.exit(main(["ebook-convert", *sys.argv[1:]]))

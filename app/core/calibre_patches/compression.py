"""The compression of MOBI, AZW3, PDB and TCR, in C. See native/ for how it differs from Calibre's."""

from __future__ import annotations

import ctypes
from collections.abc import Callable

_LIBRARY = "/usr/local/lib/libebook_compress.so"


def _load(name: str, room: Callable[[int], int]) -> Callable[[bytes], bytes]:
    """The function `name` of the library. `room` tells how long its output can get."""
    function = getattr(ctypes.CDLL(_LIBRARY), name)
    function.restype = ctypes.c_long
    function.argtypes = (ctypes.c_char_p, ctypes.c_long, ctypes.c_char_p)

    def compress(data: bytes) -> bytes:
        if not data:
            return b""
        data = bytes(data)
        out = ctypes.create_string_buffer(room(len(data)))
        size = function(data, len(data), out)
        if size < 0:
            raise MemoryError
        return ctypes.string_at(out, size)

    return compress


def apply() -> None:
    from calibre.ebooks.compression import palmdoc, tcr

    compress_palmdoc = _load("palmdoc_compress", lambda size: 2 * size)
    compress_tcr = _load("tcr_compress", lambda size: size + 66000)
    sample = b"the cat and the hat and the cat"
    if compress_palmdoc(sample) != palmdoc.compress_doc(sample):
        raise RuntimeError("PalmDOC output differs")
    if not compress_tcr(sample).startswith(tcr.compress(sample)[:9]):
        raise RuntimeError("TCR output differs")

    palmdoc.compress_doc = compress_palmdoc
    tcr.compress = compress_tcr

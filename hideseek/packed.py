"""JSON responses encoded and gzipped once, then served as bytes with an ETag.

FastAPI would otherwise walk every coordinate through jsonable_encoder, and the gzip middleware
would recompress hundreds of KB, on every request."""
from __future__ import annotations

import gzip
import hashlib
import json
import threading

from fastapi import Request, Response

GZIP_LEVEL = 6              # zlib's default: within a few % of level 9's size, several times faster to build
RESULTS_CACHE_SIZE = 256

_results: dict[int, tuple] = {}
_results_lock = threading.Lock()


def _pack(value) -> tuple[bytes, bytes, str]:
    raw = json.dumps(value, separators=(",", ":")).encode()
    return raw, gzip.compress(raw, GZIP_LEVEL), f'"{hashlib.blake2b(raw, digest_size=12).hexdigest()}"'


def _respond(request: Request, packed: tuple[bytes, bytes, str]) -> Response:
    raw, zipped, etag = packed
    headers = {"ETag": etag, "Vary": "Accept-Encoding", "Cache-Control": "no-cache"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    if "gzip" in request.headers.get("accept-encoding", ""):
        return Response(zipped, media_type="application/json", headers={**headers, "Content-Encoding": "gzip"})
    return Response(raw, media_type="application/json", headers=headers)


def map_json(request: Request, snap, key: tuple, build) -> Response:
    """Static map data. The bytes live on the snapshot, so a reloaded map gets fresh ones."""
    cache = snap.__dict__.setdefault("_packed", {})
    if key not in cache:
        cache[key] = _pack(build())
    return _respond(request, cache[key])


def result_json(request: Request, value: dict) -> Response:
    """A preview or advice result. The game returns repeat results as the same object, so entries are
    keyed by identity (and hold the object, so its id can't be reused)."""
    with _results_lock:
        hit = _results.get(id(value))
    if hit is None or hit[0] is not value:
        hit = (value, _pack(value))
        with _results_lock:
            _results[id(value)] = hit
            if len(_results) > RESULTS_CACHE_SIZE:
                _results.pop(next(iter(_results)))
    return _respond(request, hit[1])

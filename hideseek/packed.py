"""Responses encoded and gzipped once, then served as bytes with an ETag.

FastAPI would otherwise walk every coordinate through jsonable_encoder, and the gzip middleware
would recompress hundreds of KB, on every request."""
from __future__ import annotations

import gzip
import hashlib
import json
import mimetypes
import threading
from functools import lru_cache
from pathlib import Path

from fastapi import Request, Response

GZIP_LEVEL = 6              # zlib's default: within a few % of level 9's size, several times faster to build
RESULTS_CACHE_SIZE = 256

_results: dict[int, tuple] = {}
_results_lock = threading.Lock()


def _pack_bytes(raw: bytes, zip_it: bool = True) -> tuple[bytes, bytes | None, str]:
    return raw, gzip.compress(raw, GZIP_LEVEL) if zip_it else None, f'"{hashlib.blake2b(raw, digest_size=12).hexdigest()}"'


def _pack(value) -> tuple[bytes, bytes | None, str]:
    return _pack_bytes(json.dumps(value, separators=(",", ":")).encode())


def _respond(request: Request, packed: tuple[bytes, bytes | None, str], media: str = "application/json",
             cache: str = "no-cache") -> Response:
    raw, zipped, etag = packed
    headers = {"ETag": etag, "Vary": "Accept-Encoding", "Cache-Control": cache}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    if zipped is None:                  # already compressed; naming an encoding keeps the gzip middleware off it
        return Response(raw, media_type=media, headers={**headers, "Content-Encoding": "identity"})
    if "gzip" in request.headers.get("accept-encoding", ""):
        return Response(zipped, media_type=media, headers={**headers, "Content-Encoding": "gzip"})
    return Response(raw, media_type=media, headers=headers)


@lru_cache(maxsize=256)
def _packed_file(path: Path) -> tuple[bytes, bytes | None, str]:
    return _pack_bytes(path.read_bytes(), zip_it=path.suffix in (".js", ".css", ".svg"))


def asset_file(request: Request, path: Path) -> Response:
    """A built web file. Vite names each by its content hash, so a cached copy can never be stale."""
    media = {".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2"}.get(path.suffix) \
        or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return _respond(request, _packed_file(path), media, "public, max-age=31536000, immutable")


def map_png(request: Request, snap, key: tuple, build) -> Response:
    """A map image, kept like `map_json`."""
    cache = snap.__dict__.setdefault("_packed", {})
    if key not in cache:
        cache[key] = _pack_bytes(build(), zip_it=False)
    return _respond(request, cache[key], "image/png")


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

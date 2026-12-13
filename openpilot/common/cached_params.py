"""Params wrapper that reuses recent reads for a short time.

A device Params read costs about 25-30 us. A 100 Hz loop that re-reads a
dozen settings every frame spends several percent of a core on file I/O, while
the settings themselves change only when the user edits them. CachedParams
serves a read from memory for up to `ttl` seconds and then reads the file again,
so a changed setting takes effect at most `ttl` seconds later.

Only the plain readers are cached: get, get_bool, get_int and get_float.
- A blocking read (block=True, by keyword or position) always goes to Params.
- A read that raises is not cached; the next call reads Params again.
- Only immutable results (None, bool, int, float, str, bytes) are cached, so a
  caller cannot change a cached value by mutating what it received.
- Any other attribute, including every write, is forwarded to the wrapped
  Params. A blocking write through this wrapper also empties the cache, so this
  process sees its own write at once. A nonblocking write may land later; a read
  in between can cache the old value for up to `ttl`.

Keep reads that must react within one frame (for example IPC-style flags set by
another process) on the wrapped Params, available as `.raw`.
"""
import time
from collections.abc import Callable

_IMMUTABLE = (type(None), bool, int, float, str, bytes)
_WRITE_PREFIXES = ("put", "remove", "clear")


class CachedParams:
  def __init__(self, params, ttl: float, clock: Callable[[], float] = time.monotonic):
    self.raw = params
    self._ttl = ttl
    self._clock = clock
    self._cache: dict = {}

  def _read(self, name: str, key, args: tuple, kwargs: dict):
    reader = getattr(self.raw, name)
    # Every Params reader takes block as its first optional argument.
    if kwargs.get("block") or (args and args[0]):
      return reader(key, *args, **kwargs)
    try:
      cache_key = (name, key, args, tuple(sorted(kwargs.items())))
      hash(cache_key)
    except TypeError:
      return reader(key, *args, **kwargs)

    now = self._clock()
    hit = self._cache.get(cache_key)
    # A clock that goes backwards also forces a fresh read.
    if hit is not None and 0.0 <= now - hit[0] < self._ttl:
      return hit[1]

    value = reader(key, *args, **kwargs)
    if type(value) in _IMMUTABLE:
      self._cache[cache_key] = (now, value)
    return value

  def get(self, key, *args, **kwargs):
    return self._read("get", key, args, kwargs)

  def get_bool(self, key, *args, **kwargs):
    return self._read("get_bool", key, args, kwargs)

  def get_int(self, key, *args, **kwargs):
    return self._read("get_int", key, args, kwargs)

  def get_float(self, key, *args, **kwargs):
    return self._read("get_float", key, args, kwargs)

  def invalidate(self) -> None:
    self._cache.clear()

  def __getattr__(self, name):
    attr = getattr(self.raw, name)
    if callable(attr) and name.startswith(_WRITE_PREFIXES):
      def write(*args, **kwargs):
        try:
          return attr(*args, **kwargs)
        finally:
          self._cache.clear()
      return write
    return attr

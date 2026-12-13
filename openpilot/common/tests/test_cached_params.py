import pytest

from openpilot.common.cached_params import CachedParams


class FakeParams:
  def __init__(self, values):
    self.values = dict(values)
    self.reads = 0
    self.writes = []

  def _value(self, key):
    self.reads += 1
    value = self.values[key]
    if isinstance(value, Exception):
      raise value
    return value

  def get(self, key, block=False, return_default=False):
    return self._value(key)

  def get_bool(self, key):
    return bool(self._value(key))

  def get_int(self, key):
    return int(self._value(key))

  def get_float(self, key):
    return float(self._value(key))

  def put_bool(self, key, value):
    self.writes.append((key, value))
    self.values[key] = value

  def check_key(self, key):
    return key in self.values


class Clock:
  def __init__(self):
    self.now = 100.0

  def __call__(self):
    return self.now


def make(values, ttl=0.1):
  raw, clock = FakeParams(values), Clock()
  return CachedParams(raw, ttl, clock), raw, clock


@pytest.mark.parametrize("reader,value,expected", [
  ("get", "abc", "abc"), ("get_bool", 1, True), ("get_int", "7", 7), ("get_float", "1.5", 1.5),
])
def test_reuses_value_within_ttl_and_rereads_after(reader, value, expected):
  params, raw, clock = make({"K": value})
  assert getattr(params, reader)("K") == expected
  raw.values["K"] = "0" if reader != "get_bool" else 0
  clock.now += 0.099
  assert getattr(params, reader)("K") == expected
  assert raw.reads == 1
  clock.now += 0.001
  assert getattr(params, reader)("K") != expected
  assert raw.reads == 2


def test_each_reader_key_and_argument_set_is_cached_separately():
  params, raw, _ = make({"A": "1", "B": "2"})
  assert params.get_int("A") == 1 and params.get_int("B") == 2 and params.get("A") == "1"
  assert params.get("A", return_default=True) == "1"
  assert raw.reads == 4
  params.get_int("A"), params.get_int("B"), params.get("A"), params.get("A", return_default=True)
  assert raw.reads == 4


def test_blocking_read_always_goes_to_params():
  params, raw, _ = make({"CarParams": b"cp"})
  assert params.get("CarParams", block=True) == b"cp"
  assert params.get("CarParams", block=True) == b"cp"
  assert params.get("CarParams", True) == b"cp"
  assert params.get("CarParams", True) == b"cp"
  assert raw.reads == 4


def test_failed_read_is_not_cached():
  params, raw, _ = make({"K": KeyError("missing")})
  for _ in range(2):
    with pytest.raises(KeyError):
      params.get("K")
  assert raw.reads == 2
  raw.values["K"] = "ok"
  assert params.get("K") == "ok"


def test_mutable_results_are_not_cached():
  params, raw, _ = make({"K": {"a": 1}})
  first = params.get("K")
  first["a"] = 2
  params.get("K")
  assert raw.reads == 2


def test_write_through_wrapper_clears_cache():
  params, raw, _ = make({"AlwaysLateral": 0})
  assert params.get_bool("AlwaysLateral") is False
  params.put_bool("AlwaysLateral", 1)
  assert raw.writes == [("AlwaysLateral", 1)]
  assert params.get_bool("AlwaysLateral") is True


def test_clock_going_backwards_forces_a_fresh_read():
  params, raw, clock = make({"K": "1"})
  params.get("K")
  clock.now -= 5.0
  params.get("K")
  assert raw.reads == 2


def test_other_attributes_and_raw_reach_wrapped_params():
  params, raw, _ = make({"K": 1})
  assert params.check_key("K") and not params.check_key("X")
  params.get_bool("K")
  raw.values["K"] = 0
  # .raw skips the cache, for flags that must be seen on the next frame.
  assert params.raw.get_bool("K") is False
  assert params.get_bool("K") is True

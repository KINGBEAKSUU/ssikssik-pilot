"""Jetlink-only service window. Never override the vehicle's onroad state."""
import os
from pathlib import Path
import threading
import time

ROOT = Path("/dev/shm")
PARK = ROOT / "ssikssik-jetlink-park"
REQUEST = ROOT / "ssikssik-jetlink-request"
DONE = ROOT / "ssikssik-jetlink-done"
TTL = 0.5


def _read(path):
  try:
    return int(path.read_bytes())
  except (OSError, ValueError):
    return 0


def _publish(path, value):
  try:
    tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(str(value))
    tmp.replace(path)
  except OSError:
    return False
  return True


def in_park():
  stamp = _read(PARK)
  return stamp > 0 and 0 <= time.monotonic_ns() - stamp < TTL * 1e9


def editable(params):
  return (params.get_bool("IsOffroad") and not params.get_bool("IsOnroad")) or in_park()


def request():
  if in_park():
    _publish(REQUEST, time.monotonic_ns())


def pending():
  token = _read(REQUEST)
  return token if token > _read(DONE) else 0


def complete(token):
  if token:
    _publish(DONE, token)


def servicing():
  return in_park() and bool(pending())


def stationary(sm, now):
  for key in ("carState", "carControl", "selfdriveState"):
    if not sm.valid[key] or not 0 <= now - sm.logMonoTime[key] < 250_000_000:
      return False
  car, control, state = sm["carState"], sm["carControl"], sm["selfdriveState"]
  return (car.canValid and car.gearShifter == "park" and car.standstill and abs(car.vEgo) < 0.1
          and not (control.enabled or control.latActive or control.longActive or state.enabled or state.active))


class ParkMonitor:
  """Use modeld's existing messages. Only publish while stopped in P, to RAM."""
  def __init__(self):
    self.since = self.last = 0
    self.pause = self.disabled = False

  def update(self, sm, params):
    now = time.monotonic_ns()
    if not stationary(sm, now):
      if self.last:
        _publish(PARK, 0)
      self.since = self.last = 0
      self.pause = self.disabled
      return self.pause
    if self.last and now - self.last >= TTL * 1e9:
      self.since = self.last = 0
      self.pause = self.disabled
    if not self.since:
      self.since = now
    if now - self.since >= 500_000_000 and now - self.last >= 150_000_000:
      self.last = now
      _publish(PARK, now)
      self.disabled = not params.get_bool("SsikssikJetlinkUSB")
      self.pause = self.disabled or bool(pending())
    return self.pause

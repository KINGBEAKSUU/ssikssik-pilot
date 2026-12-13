import math
import time


SSIKSSIK_MAN_TIMEOUT = 1.0
LANE_CHANGE_BOOST_HOLD_S = 1.5


def curve_speed_kph(nav) -> float:
  if getattr(nav, "desiredSource", "") in ("route", "vturn", "hda_curve", "hda_ramp"):
    speed = getattr(nav, "desiredSpeed", 0)
    if 0 < speed <= 250:
      return speed
  return math.inf


def get_ssikssik_man(sm):
  """Return a received navigation cap, never the zero-initialized SubMaster value.

  carrotMan is registered as an on-demand service, so alive/valid alone do not
  prove that it has published anything or that its last message is still fresh.
  Its publisher normally runs at 20 Hz. Navigation caps must be positive;
  traffic/lead stopping is handled independently by the longitudinal planner.
  """
  service = 'carrotMan'
  if not (sm.seen[service] and sm.alive[service] and sm.valid[service]):
    return None
  age = time.monotonic() - sm.recv_time[service]
  if not 0.0 <= age <= SSIKSSIK_MAN_TIMEOUT:
    return None
  ssikssik_man = sm[service]
  return ssikssik_man if 0 < ssikssik_man.desiredSpeed <= 250 else None

"""Bounded EV4 curve anticipation from distance-aligned lane observations."""
import math
from collections import deque

import numpy as np

from openpilot.cereal import log
from openpilot.common.realtime import DT_CTRL
from openpilot.selfdrive.modeld.constants import ModelConstants
from openpilot.selfdrive.controls.lib.drive_helpers import ENTRY_LEAD_MAX_CURVATURE, ENTRY_LEAD_MAX_FRACTION, clip_curvature


# modelV2 publishes lane boundaries on this fixed longitudinal grid. Fit
# quadratic curvature at three distances. The response to a cubic gives
# the effective distance of each fit on a linearly tightening bend.
_X = np.asarray(ModelConstants.X_IDXS[:17])
_FITS = np.zeros((3, len(_X)))
for _i, _span in enumerate((slice(0, 13), slice(6, 15), slice(8, 17))):
  _FITS[_i, _span] = 2 * np.linalg.pinv(np.vander(_X[_span], 3))[0]
_DISTANCES = _FITS @ (_X**3 / 6.)


def _lanes(model):
  if (len(model.laneLines) != 4 or len(model.laneLineProbs) != 4 or len(model.laneLineStds) != 4 or
      not all(.90 <= model.laneLineProbs[i] <= 1. and 0. < model.laneLineStds[i] < .15 for i in (1, 2))):
    return None
  left, right = model.laneLines[1], model.laneLines[2]
  for line in (left, right):
    xs = line.x
    if len(xs) < len(_X) or len(xs) != len(line.y) or not all(abs(xs[i] - x) < .01 for i, x in enumerate(_X)):
      return None
  left_y, right_y = np.array(list(left.y)[:17]), np.array(list(right.y)[:17])
  width = right_y - left_y
  if not (3.0 <= width.min() and width.max() <= 4.1 and np.ptp(width) < .35 and abs(left_y[0] + right_y[0]) < .8):
    return None
  bends = _FITS @ np.stack((left_y, right_y), axis=1)
  if not np.all(np.abs(bends[:, 0] - bends[:, 1]) < .00045):
    return None
  return bends.mean(axis=1)


class HighSpeedCurve:
  def __init__(self):
    self.history = deque(maxlen=48)
    self.reset()

  def reset(self):
    self.extra = 0.
    self.previous = None
    self._clear_observations()

  def _clear_observations(self):
    self.history.clear()
    self.stamp = self.distance = self.target = self.since = 0.

  def update(self, cs, model, now, eligible, curvature, lead, roll, limits):
    speed = cs.vEgo
    k = model.action.desiredCurvature
    stamp = model.timestampEof * 1e-9
    if (not eligible or not 80. <= speed*3.6 <= 130. or not cs.canValid or str(cs.gearShifter) != 'drive' or
        cs.steeringPressed or cs.brakePressed or cs.leftBlinker or cs.rightBlinker or
        (cs.turnSignalDriverValid and cs.turnSignalDriverDirection != 0) or
        model.meta.desire != log.Desire.none or model.meta.laneChangeState != log.LaneChangeState.off or
        not all(math.isfinite(x) for x in (k, curvature, lead, roll)) or stamp <= 0. or not 0. <= now - stamp < .15):
      self.reset()
      return 0.
    if stamp != self.stamp:
      self._observe(model, speed, stamp, now - stamp)

    # Keep the lead out of the derivative used by EntryLeadCorrector. Never
    # reverse, start a turn, or amplify the original lead on unwind.
    base = curvature + lead
    if self.previous is None or curvature * lead <= 0. or k * curvature <= 0.:
      self.extra = 0.
    else:
      sign = math.copysign(1., curvature)
      headroom = min(ENTRY_LEAD_MAX_FRACTION * abs(curvature), ENTRY_LEAD_MAX_CURVATURE) - abs(lead)
      step = .20 * DT_CTRL / speed**2
      target = max(0., sign * self.target)
      previous = sign * self.extra
      amount = max(previous - step, min(target, previous + step))
      amount = max(0., min(headroom, .04 / speed**2, amount))
      if amount:
        bounded, _ = clip_curvature(speed, self.previous, base + sign*amount, roll, *limits)
        amount = max(0., min(amount, sign * (bounded - base)))
      self.extra = sign * amount
    self.previous = base + self.extra
    return self.extra

  def _observe(self, model, speed, stamp, age):
    dt = stamp - self.stamp
    if not .025 <= dt <= .09 or (self.history and self.history[-1][2] * model.action.desiredCurvature < 0.):
      self._clear_observations()
    bends = _lanes(model)
    if bends is None:
      self._clear_observations()
      self.stamp = stamp
      return
    if self.history:
      self.distance += (speed + self.history[-1][1]) * .5 * dt
    self.stamp = stamp
    k = model.action.desiredCurvature
    self.history.append((self.distance, speed, k, bends))
    target = self._target(speed, k, age)
    self.since = (self.since or stamp) if target else 0.
    self.target = target if stamp - self.since >= .15 else 0.

  def _target(self, speed, k, age):
    v2 = speed**2
    if len(self.history) < 8 or not .18 <= abs(k) * v2 < 1.9:
      return 0.
    sign = 1 if k > 0. else -1
    growth = sign * (k - self.history[-7][2])
    if growth * v2 < .01 or sign * self.history[-7][2] <= 0.:
      return 0.
    # Compare the same stretch seen at three ranges. Use only preceding
    # camera frames and the distance travelled since each was captured.
    station = self.distance + speed * age
    if self.history[0][0] + _DISTANCES[-1] > station:
      return 0.
    distances = [h[0] for h in self.history]
    aligned = [sign * np.interp(station - x, distances, [h[3][i] for h in self.history])
               for i, x in enumerate(_DISTANCES)]
    forward = sign * self.history[-1][3]
    if (min(aligned) <= 0. or max(aligned) - min(aligned) > .00030 or
        min(forward) <= abs(k) + .08/v2 or min(aligned) < abs(k) - .08/v2):
      return 0.
    gap = sorted(aligned)[1] - abs(k)
    if gap * v2 <= .035:
      return 0.
    # Cap the target by the recent increase, half the estimated gap,
    # 8% of the model request and 0.04 m/s² additional lateral acceleration.
    return sign * min(.04/v2, .08*abs(k), .5*gap, growth)

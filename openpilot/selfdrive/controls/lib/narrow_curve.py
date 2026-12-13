"""EV4 low-speed entry damping on narrow roads without painted lane guidance."""
import math

from openpilot.cereal import log


def _samples(line):
  # Require real support at each distance, never extrapolate near a blind bend.
  xs, ys = line.x, line.y
  if len(xs) != len(ys) or len(xs) < 2 or not math.isfinite(xs[0]) or xs[0] > 1.:
    return None
  out = []
  i = 0
  for distance in (1., 5., 10.):
    while i + 1 < len(xs) and xs[i+1] < distance:
      if not xs[i] < xs[i+1]:
        return None
      i += 1
    if i + 1 >= len(xs) or not xs[i] < xs[i+1] or not math.isfinite(xs[i+1]):
      return None
    value = ys[i] + (ys[i+1] - ys[i]) * (distance - xs[i]) / (xs[i+1] - xs[i])
    if not math.isfinite(value):
      return None
    out.append(value)
  return out


def _inside_growth(model, side):
  """Return inward path growth in metres, or None without reliable inside bias."""
  if (len(model.roadEdges) != 2 or len(model.roadEdgeStds) != 2 or len(model.laneLineProbs) != 4 or
      not all(0. < s <= .55 for s in model.roadEdgeStds) or
      not all(0. <= model.laneLineProbs[i] < .35 for i in (1, 2))):
    return None
  left, right = (_samples(edge) for edge in model.roadEdges)
  path = _samples(model.position)
  if not left or not right or not path or not left[0] < -1. or not right[0] > 1.:
    return None
  widths = [r-l for l, r in zip(left, right, strict=True)]
  if min(widths) < 2.8 or max(widths) > 4.2 or max(widths) - min(widths) > .55:
    return None
  # Subtract the near tangent. A straight road seen obliquely is not a curve.
  if not all(side * (z[2] - z[1] - 1.25 * (z[1] - z[0])) > .045 for z in (left, right)):
    return None
  bias = [side * (p - (l+r)*.5) for p, l, r in zip(path, left, right, strict=True)]
  if (bias[1] > .20 and bias[2] > .32 and
      all(1.05 <= w*.5 - b <= 1.65 for w, b in zip(widths[1:], bias[1:], strict=True))):
    return bias[2] - bias[0]
  return None


class NarrowCurveEntry:
  def __init__(self):
    self.reset()

  def scale_lead(self, lead, weight, speed, dt):
    # Never change the sign or add lead. Restore the original anticipation
    # over at most 200 ms when evidence disappears during the same entry.
    if not lead or not 4. <= speed < 40./3.6 or self.lead_reduction * lead < 0.:
      self.lead_reduction = 0.
      return lead
    step = dt / .20
    previous = abs(self.lead_reduction)
    reduction = max(0., previous - step, min(1., weight, previous + step))
    self.lead_reduction = math.copysign(reduction, lead)
    return lead * (1. - reduction)

  def reset(self):
    self.lead_reduction = 0.
    self._reset_detection()

  def _reset_detection(self):
    self._smoothing = 0.
    self.stamp = self.start = self.side = self.weight = 0

  def update(self, cs, model, radar, nav, now, active):
    v, k = cs.vEgo, model.action.desiredCurvature
    stamp = model.timestampEof * 1e-9
    if not active:
      self._reset_detection()
      return 0.
    errors = radar.radarErrors
    if (not cs.canValid or str(cs.gearShifter) != 'drive' or not 4. <= v < 40./3.6 or
        not .004 <= abs(k) <= .035 or stamp <= 0. or not 0. <= now - stamp < .18 or
        cs.steeringPressed or cs.brakePressed or cs.leftBlinker or cs.rightBlinker or
        (cs.turnSignalDriverValid and cs.turnSignalDriverDirection != 0) or cs.leftBlindspot or cs.rightBlindspot or
        not cs.vehicleNaviAvailable or cs.naviMotorway or cs.vehicleNaviControlledAccessRoad or cs.vehicleNaviCurveRoadAllowed or
        cs.vehicleNaviMainline or cs.vehicleNaviJunctionType or max(cs.vehicleNaviLaneCount, cs.vehicleNaviMappedLaneCount) > 1 or
        (cs.vehicleNaviTurnInfo > 0 and not cs.vehicleNaviTurnDistance > 60.) or
        (nav.xTurnInfo > 0 and not nav.xDistToTurn > 60.) or
        model.meta.desire != log.Desire.none or model.meta.laneChangeState != log.LaneChangeState.off or
        errors.canError or errors.radarFault or errors.wrongConfig or errors.radarUnavailableTemporary or
        radar.closingMerge or radar.leadCutInRisk.status or
        any(l.status and l.dRel < 40. for l in (radar.leadOne, radar.leadTwo, radar.leadLeft, radar.leadRight)) or
        any(l.dRel < 40. for group in (radar.leadsCenter, radar.leadsLeft, radar.leadsRight, radar.leadsLeft2, radar.leadsRight2, radar.leadsCutIn) for l in group)):
      self._reset_detection()
      return 0.
    side = 1 if k > 0 else -1
    if stamp == self.stamp and side == self.side:
      return self.weight
    growth = _inside_growth(model, side)
    if growth is None or growth <= 0.:
      self._reset_detection()
      return 0.
    if side != self.side or not .02 <= stamp - self.stamp <= .12:
      self._smoothing = 0.
      self.start = stamp
    self.stamp, self.side = stamp, side
    if growth <= .08:
      # The path still leans inward but has stopped moving further inside.
      # Fade only existing smoothing. New entries still need full confirmation.
      self.start = 0.
      self.weight = 0.
      return 0.
    if not self.start:
      self.start = stamp
    # Confirm for 200 ms, then ramp in over 200 ms. Fade at both speed boundaries.
    self.weight = max(0., min(1., (stamp - self.start - .20) / .2, (40. - v*3.6) / 5., (v-4.) / 1.5))
    return self.weight

  def smoothing_weight(self, growing, dt):
    # Only a confirmed entry can seed this fade. Decay at control frequency
    # over at most 200 ms, with a gentle end as the normal gain returns.
    if not growing or self.weight or not self._smoothing:
      self._smoothing = self.weight if growing else 0.
    else:
      self._smoothing = max(0., math.sqrt(self._smoothing) - dt / .20) ** 2
    return self._smoothing

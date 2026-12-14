"""EV4 camera SCC response to an already authorized lead restart."""

import math

from opendbc.car.hyundai.stopping import DT, SCC_STOP_JERK_UPPER, STOP_SPEED

MAX_RADAR_GAP_NS = 150_000_000
RESTART_WINDOW_NS = 150_000_000
CONFIRM_WINDOW_NS = 200_000_000  # up to four 20 Hz radar periods from the first PID request
HELD_WINDOW_NS = 300_000_000
INITIAL_ACCEL = 0.20  # m/s², end the faster ramp here, never a target or floor
HELD_ACCEL = 0.40  # only while still held behind a lead that keeps pulling away


def restart_plan(sm, now):
  if not all(sm.valid[k] and sm.alive[k] and 0 <= now - sm.recv_time[k] <= .15
             for k in ("longitudinalPlan", "carControl", "radarState", "selfdriveState")):
    return None
  if sm["selfdriveState"].experimentalMode or not sm["selfdriveState"].enabled:
    return None
  return sm["longitudinalPlan"]


class Ev4LeadRestart:
  def __init__(self):
    self.reset()

  def reset(self):
    self.track = -1
    self.stamp = 0
    self.quiet_since = 0
    self.anchor = None
    self.distance = None
    self.opening_since = 0
    self.start = 0
    self.start_distance = None
    self.last_request = 0.
    self.confirmed = False

  def _observe(self, lead, stamp):
    # carStateMonoTime changes with the full radar selection. Reusing the
    # same input on multiple SCC frames cannot establish motion.
    if self.track != lead.radarTrackId or not 0 <= stamp - self.stamp <= MAX_RADAR_GAP_NS:
      self.reset()
    if stamp == self.stamp:
      return
    # A range jump may be a reassigned ID. Require a new stationary history.
    if self.distance is not None and abs(lead.dRel - self.distance) > .35 + abs(lead.vRel) * (stamp - self.stamp) * 1e-9:
      self.reset()
    self.track = lead.radarTrackId
    self.stamp = stamp
    self.distance = lead.dRel
    if abs(lead.vRel) <= .15 and abs(lead.vLead) <= .15:
      self.quiet_since = self.quiet_since or stamp
      if stamp - self.quiet_since >= 200_000_000:
        self.anchor = lead.dRel
    else:
      self.quiet_since = 0
    if (self.anchor is not None and 3.5 <= lead.dRel <= 12. and lead.dRel >= self.anchor + .15
        and min(lead.vRel, lead.vLead) >= .30):
      self.opening_since = self.opening_since or stamp
    else:
      self.opening_since = 0

  def upper_limit(self, CS, CC, now_ns, previous, upper):
    cs = CS.out
    radar = CS.radarState
    plan = getattr(CS, "ev4_departure_plan", None)
    motion = CS.ev4_stop_motion
    wheels = cs.wheelSpeeds
    if (plan is None or radar is None or not CC.enabled or not CC.longActive or CC.cruiseControl.override
        or not cs.canValid or not cs.cruiseState.available or cs.cruiseCancelState or cs.gearShifter != "drive" or not cs.standstill
        or cs.brakePressed or cs.gasPressed or cs.brakeHoldActive or cs.parkingBrake or CS.softHoldActive
        or CS.paddle_button_prev or CS.paddle_hold_frames or CS.scc_control is None
        or not CS.canfdSccHoldActive or motion is None or not motion.stationary
        or not all(abs(v) <= STOP_SPEED for v in (cs.vEgo, cs.vEgoRaw, wheels.fl, wheels.fr, wheels.rl, wheels.rr))
        or radar.leadTwo.status or radar.closingMerge or radar.leadCutInRisk.status
        or not radar.carStateMonoTime or not 0 <= now_ns - radar.carStateMonoTime <= MAX_RADAR_GAP_NS):
      self.reset()
      return upper

    lead = radar.leadOne
    if (not lead.status or not lead.radar or lead.radarTrackId < 0 or lead.fcw or lead.cutOutTime != 0. or lead.dRel <= 0.
        or not all(math.isfinite(v) for v in (lead.dRel, lead.dPath, lead.vRel, lead.vLead, lead.aLeadK))
        or abs(lead.dPath) > 1.2 or min(lead.vRel, lead.vLead) < -.15):
      self.reset()
      return upper

    actuators = CC.actuators
    if self.start and actuators.longControlState == "stopping":
      self.reset()
    last_distance = self.distance
    self._observe(lead, radar.carStateMonoTime)
    if actuators.longControlState == "stopping":
      return upper

    # Require the same opening track at both planning and sending time.
    # No new acceleration, StopReq release or re-arming in a moving episode.
    if (actuators.longControlState != "pid" or actuators.smoothLeadStop or self.anchor is None
        or lead.dRel > 12. or lead.dRel < self.anchor
        or min(lead.vLead, lead.vRel) < .5 or lead.aLeadK < .3
        or plan.shouldStop or plan.fcw or not plan.allowThrottle or plan.smoothLeadStop or not plan.hasLead
        or plan.xState != 0 or plan.trafficState not in (0, 2) or plan.signalAssistAction not in (0, 3)
        or plan.longitudinalPlanSource not in ("lead0", "cruise") or plan.myDrivingMode not in (2, 3, 4)
        or not (plan.fastLeadMask & 1) or plan.fastLeadTrackId != self.track
        or not all(math.isfinite(v) for v in (plan.aTarget, actuators.accel, actuators.jerk))
        or plan.aTarget < .10 or actuators.accel < .10 or actuators.accel <= previous or actuators.jerk < 0.
        or actuators.accel < self.last_request
        or not 0. <= previous < HELD_ACCEL or not 0. < upper <= SCC_STOP_JERK_UPPER
        or (self.start and not 0 <= now_ns - self.start < HELD_WINDOW_NS)):
      self.reset()
      return upper

    # Range can trail velocity by a few radar samples. Keep the stationary
    # history briefly across PID entry, with the ordinary limit until both
    # agree. Never restart this window or retry after losing confirmation.
    if not self.start:
      self.start = now_ns
      self.start_distance = lead.dRel
    self.last_request = actuators.accel
    elapsed = now_ns - self.start
    opening = (self.opening_since and radar.carStateMonoTime - self.opening_since >= 80_000_000
               and lead.dRel >= max(3.5, self.anchor + .20))
    if not self.confirmed and (elapsed >= CONFIRM_WINDOW_NS or previous >= INITIAL_ACCEL
                               or (elapsed > 0 and lead.dRel < last_distance)):
      self.reset()
      return upper
    if not opening:
      if self.confirmed or lead.dRel < last_distance:
        self.reset()
      return upper
    self.confirmed = True

    # A slow hold release can outlast the initial ramp. Only follow a rising
    # request further if there is fresh, additional separation during PID.
    pulling_away = (lead.dRel >= self.start_distance + .05 and lead.dRel >= last_distance
                    and min(lead.vLead, lead.vRel) >= .8 and lead.aLeadK >= .5
                    and plan.aTarget >= .20 and actuators.jerk > 0.)
    limit = HELD_ACCEL if pulling_away else INITIAL_ACCEL
    if previous >= limit or (not pulling_away and elapsed >= RESTART_WINDOW_NS):
      self.reset()
      return upper
    # Keep the existing stop-phase upper limit briefly. The ordinary SCC
    # limiter still targets the original accel and retains its braking rate.
    return max(upper, min(SCC_STOP_JERK_UPPER, (limit - previous) / DT))

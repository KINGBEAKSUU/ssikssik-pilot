from types import SimpleNamespace as NS

import pytest

from openpilot.cereal import car, log
from opendbc.car.hyundai.canfd_signals import Ev4StopMotion
from opendbc.car.hyundai.ev4_lead_restart import Ev4LeadRestart, restart_plan
from opendbc.car.hyundai.stopping import CanfdStopping
from opendbc.car.hyundai.tests.test_stopping import send


class Inputs(dict):
  def __init__(self):
    super().__init__(carControl=car.CarControl.new_message(), radarState=log.RadarState.new_message(),
                     selfdriveState=log.SelfdriveState.new_message(enabled=True), longitudinalPlan=log.LongitudinalPlan.new_message())
    self.valid = dict.fromkeys(self, True)
    self.alive = dict.fromkeys(self, True)
    self.recv_time = dict.fromkeys(self, 9.95)


@pytest.mark.parametrize("key", ["carControl", "selfdriveState", "radarState", "longitudinalPlan"])
@pytest.mark.parametrize("failure", ["invalid", "dead", "old", "future"])
def test_restart_plan_requires_fresh_inputs(key, failure):
  sm = Inputs()
  assert restart_plan(sm, 10.) is sm["longitudinalPlan"]
  if failure == "invalid":
    sm.valid[key] = False
  elif failure == "dead":
    sm.alive[key] = False
  else:
    sm.recv_time[key] = 9.84 if failure == "old" else 10.01
  assert restart_plan(sm, 10.) is None


def test_experimental_and_disabled_have_no_restart_plan():
  sm = Inputs()
  sm["selfdriveState"].experimentalMode = True
  assert restart_plan(sm, 10.) is None
  sm["selfdriveState"].experimentalMode = sm["selfdriveState"].enabled = False
  assert restart_plan(sm, 10.) is None


class Restart:
  def __init__(self):
    self.gate = Ev4LeadRestart()
    self.pl = log.LongitudinalPlan.new_message(hasLead=True, aTarget=.25, allowThrottle=True, myDrivingMode=3,
                                              longitudinalPlanSource="lead0", fastLeadMask=1, fastLeadTrackId=39)
    self.radar = log.RadarState.new_message()
    self.lead = self.radar.leadOne
    self.lead.status = self.lead.radar = True
    self.lead.radarTrackId = 39
    self.lead.dRel = 4.
    self.cs = car.CarState.new_message(standstill=True, gearShifter="drive", canValid=True)
    self.cs.cruiseState.available = True
    self.state = NS(out=self.cs, radarState=self.radar, ev4_departure_plan=self.pl, paddle_button_prev=0,
                    paddle_hold_frames=0, softHoldActive=0, scc_control={}, canfdSccHoldActive=True)
    self.cc = car.CarControl.new_message(longActive=True, enabled=True)
    self.act = self.cc.actuators
    self.act.longControlState = "stopping"
    self.act.accel = .25
    self.act.jerk = .4

  def step(self, ms, previous=0., upper=1., *, sample=None, stationary=True):
    now = 1_000_000_000 + ms * 1_000_000
    self.radar.carStateMonoTime = now if sample is None else 1_000_000_000 + sample * 1_000_000
    self.state.ev4_stop_motion = Ev4StopMotion(now, False, True, False) if stationary else None
    return self.gate.upper_limit(self.state, self.cc, now, previous, upper)

  def follow(self):
    for i in range(0, 251, 50):
      assert self.step(i) == 1.
    self.lead.dRel = 4.25
    self.lead.vRel = self.lead.vLead = .7
    self.lead.aLeadK = .6
    for i in (300, 350, 400):
      assert self.step(i) == 1.
    self.act.longControlState = "pid"


def test_restart_only_shortens_rise_to_authorized_target():
  r = Restart()
  r.follow()
  controller = CanfdStopping()
  previous = 0.
  for i, expected in enumerate((.04, .08, .12, .16, .20, .22, .24, .25)):
    upper = r.step(420 + i * 20, previous)
    packet = send(True, controller, r.state, previous_value=previous, stopping=False, accel=r.act.accel, jerk_upper=upper)
    assert packet["StopReq"] == 0 and packet["ACCMode"] == 1
    assert packet["aReqRaw"] == pytest.approx(.25)
    assert packet["aReqValue"] == pytest.approx(expected)
    assert packet["JerkUpperLimit"] == pytest.approx(2. if i < 5 else 1.)
    assert packet["JerkLowerLimit"] == pytest.approx(1.)
    previous = packet["aReqValue"]


@pytest.mark.parametrize("object_name,field,value", [
  ("lead", "status", False), ("lead", "radar", False), ("lead", "radarTrackId", 40), ("lead", "vRel", -.1),
  ("lead", "vLead", .1), ("lead", "aLeadK", -.5), ("lead", "dRel", 4.1), ("lead", "dRel", 8.),
  ("lead", "fcw", True), ("lead", "cutOutTime", .5), ("lead", "dPath", 1.3), ("lead", "dRel", float("nan")),
  ("radar", "closingMerge", True), ("pl", "fastLeadMask", 0), ("pl", "fastLeadTrackId", 40), ("pl", "aTarget", 0.),
  ("pl", "shouldStop", True), ("pl", "hasLead", False), ("pl", "fcw", True), ("pl", "allowThrottle", False),
  ("pl", "smoothLeadStop", True), ("pl", "trafficState", 1), ("pl", "signalAssistAction", 1), ("pl", "signalAssistAction", 2),
  ("pl", "myDrivingMode", 1), ("pl", "longitudinalPlanSource", "lead1"), ("pl", "xState", 5),
  ("state", "ev4_departure_plan", None), ("state", "radarState", None), ("state", "canfdSccHoldActive", False),
  ("state", "paddle_hold_frames", 1), ("state", "paddle_button_prev", 1), ("state", "softHoldActive", 1), ("state", "scc_control", None),
  ("cs", "brakePressed", True), ("cs", "gasPressed", True), ("cs", "parkingBrake", True), ("cs", "brakeHoldActive", True),
  ("cs", "gearShifter", "reverse"), ("cs", "canValid", False), ("cs", "standstill", False), ("cs", "vEgoRaw", .06),
  ("cs", "cruiseCancelState", True), ("act", "smoothLeadStop", True),
  ("cc", "enabled", False), ("cc", "longActive", False), ("act", "longControlState", "off"), ("act", "accel", -.5),
  ("act", "jerk", -.2), ("act", "accel", float("inf")),
])
def test_interruption_revokes_response_without_resuming(object_name, field, value):
  r = Restart()
  r.follow()
  assert r.step(420) == 2.
  obj = getattr(r, object_name)
  old = getattr(obj, field)
  setattr(obj, field, value)
  assert r.step(440, .04) == 1.
  setattr(obj, field, old)
  assert r.step(460, .06) == 1.


@pytest.mark.parametrize('case', ['no_history', 'repeated', 'older', 'dropout', 'weak_range', 'too_close', 'short', 'jump'])
def test_radar_must_confirm_stopped_then_opening_same_track(case):
  r = Restart()
  if case == 'too_close':
    r.lead.dRel = 3.
  if case != 'no_history':
    for i in range(0, 251, 50):
      r.step(i)
  r.lead.dRel += {'weak_range': .1, 'jump': 1.}.get(case, .25)
  r.lead.vLead = r.lead.vRel = .7
  r.lead.aLeadK = .6
  r.step(300)
  r.step(350, sample=300 if case == 'repeated' else 350)
  r.act.longControlState = 'pid'
  assert r.step(400, sample={'repeated': 300, 'older': 290, 'short': 360, 'dropout': 550}.get(case)) == 1.


@pytest.mark.parametrize('case', ['second', 'cutin', 'override', 'wheel', 'reverse', 'stale', 're_stop', 'time', 'negative', 'high', 'zero'])
def test_no_additional_rate_on_conflict_or_expiry(case):
  r = Restart()
  r.follow()
  if case == 'second':
    r.radar.leadTwo.status = True
  elif case == 'cutin':
    r.radar.leadCutInRisk.status = True
  elif case == 'override':
    r.cc.cruiseControl.override = True
  elif case == 'wheel':
    r.cs.wheelSpeeds.rr = .06
  elif case == 'reverse':
    r.state.ev4_stop_motion = Ev4StopMotion(1_420_000_000, True, False, False)
    assert r.gate.upper_limit(r.state, r.cc, 1_420_000_000, 0., 1.) == 1.
    return
  elif case in ('re_stop', 'time'):
    assert r.step(410) == 2.
    if case == 're_stop':
      r.act.longControlState = 'stopping'
  upper = {'zero': 0., 'high': 3.}.get(case, 1.)
  assert r.step(560 if case == 'time' else 430, -.05 if case == 'negative' else 0., upper, stationary=case != 'stale') == upper


@pytest.mark.parametrize("now,sample", [(551, 400), (420, 450)])
def test_fresh_radar_message_cannot_renew_old_or_future_observations(now, sample):
  r = Restart()
  r.follow()
  assert r.step(now, sample=sample) == 1.


def test_no_rate_increase_for_a_falling_request_or_a_lead_that_closed_the_gap():
  r = Restart()
  r.follow()
  r.act.accel = .12
  assert r.step(420, previous=.15) == 1.
  r = Restart()
  r.follow()
  r.act.longControlState = "stopping"
  r.lead.vRel = -.3
  r.step(450)
  r.lead.vRel = .6
  for i in (500, 550, 600):
    r.step(i)
  r.act.longControlState = "pid"
  assert r.step(650) == 1.

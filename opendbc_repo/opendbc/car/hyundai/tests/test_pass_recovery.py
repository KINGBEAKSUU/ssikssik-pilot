from types import SimpleNamespace as NS

import pytest

from opendbc.car.hyundai.pass_recovery import PassRecovery


@pytest.mark.parametrize("side,sign", [("left", 1), ("right", -1)])
def test_early_cancel_and_driver_priority(side, sign):
  g = PassRecovery()
  cs = NS(steeringTorque=0., steeringPressed=False, steeringAngleDeg=0.)
  meta = NS(laneChangeState="laneChangeStarting", laneChangeDirection=side, autoOvertakeDirection=side)
  target = 4. * sign
  assert g.update(0, True, meta, cs, target) == (target, 250.)
  meta.laneChangeState = "off"
  assert g.update(50_000_000, True, meta, cs, target) == (0., 250.)
  assert g.update(60_000_000, True, meta, cs, -target) == (-target, 250.)
  cs.steeringPressed, cs.steeringTorque = True, -400 * sign
  cs.steeringAngleDeg = -target
  assert g.update(1_000_000_000, True, meta, cs, target) == (-target, 25.)
  cs.steeringPressed = False
  assert g.update(1_800_000_000, True, meta, cs, target) == (-target, 25.)
  assert g.update(2_500_000_000, True, meta, cs, target) == (0., 137.5)
  assert g.update(3_000_000_000, True, meta, cs, target) == (target, 250.)


@pytest.mark.parametrize("case", ["manual", "completed", "inactive", "stale"])
def test_no_spurious_cancel(case):
  g = PassRecovery()
  cs = NS(steeringTorque=0., steeringPressed=False, steeringAngleDeg=0.)
  meta = NS(laneChangeState="laneChangeStarting", laneChangeDirection="left",
            autoOvertakeDirection="none" if case == "manual" else "left")
  g.update(0, True, meta, cs, 3.)
  if case == "completed":
    meta.laneChangeState = "laneChangeFinishing"
    g.update(10, True, meta, cs, 3.)
  elif case == "inactive":
    g.update(10, False, None, cs, 3.)
  meta.laneChangeState = "off"
  assert g.update(200_000_000 if case == "stale" else 20, True, meta, cs, 3.) == (3., 250.)

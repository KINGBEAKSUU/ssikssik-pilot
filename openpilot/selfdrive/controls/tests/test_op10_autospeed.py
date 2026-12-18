import sys
import types
from types import SimpleNamespace
import unittest

import numpy as np


def _ensure_cereal_and_opendbc():
  try:
    import setproctitle  # noqa: F401
  except Exception:
    sp_mod = types.ModuleType("setproctitle")
    sp_mod.getproctitle = lambda: "test"
    sp_mod.setproctitle = lambda title: None
    sys.modules["setproctitle"] = sp_mod

  try:
    from openpilot.cereal import log  # noqa: F401
  except Exception:
    cereal_mod = types.ModuleType("openpilot.cereal")
    log_mod = types.ModuleType("openpilot.cereal.log")

    class _LongitudinalPersonality:
      aggressive = 0
      standard = 1
      relaxed = 2
      moreRelaxed = 3

    log_mod.LongitudinalPersonality = _LongitudinalPersonality
    cereal_mod.log = log_mod
    sys.modules["openpilot.cereal"] = cereal_mod
    sys.modules["openpilot.cereal.log"] = log_mod

    realtime_mod = types.ModuleType("openpilot.common.realtime")
    realtime_mod.DT_MDL = 0.05
    realtime_mod.DT_CTRL = 0.01
    sys.modules["openpilot.common.realtime"] = realtime_mod

  try:
    from opendbc.car.interfaces import ACCEL_MAX, ACCEL_MIN  # noqa: F401
  except Exception:
    opendbc_mod = types.ModuleType("opendbc")
    car_mod = types.ModuleType("opendbc.car")
    iface_mod = types.ModuleType("opendbc.car.interfaces")
    iface_mod.ACCEL_MIN = -3.5
    iface_mod.ACCEL_MAX = 2.0
    car_mod.interfaces = iface_mod
    opendbc_mod.car = car_mod
    sys.modules["opendbc"] = opendbc_mod
    sys.modules["opendbc.car"] = car_mod
    sys.modules["opendbc.car.interfaces"] = iface_mod


_ensure_cereal_and_opendbc()

from openpilot.cereal import log  # noqa: E402
from openpilot.selfdrive.controls.lib.accel_boost import AccelBoost, get_accel_boost  # noqa: E402
from openpilot.selfdrive.controls.lib.curve_speed import CurveSpeed, MAX_ACCEL_OFFSET, MAX_OFFSET_JERK  # noqa: E402
from openpilot.selfdrive.controls.lib.op10_autospeed import (  # noqa: E402
  OP10_AUTOSPEED_HYBRID,
  OP10_AUTOSPEED_OFF,
  OP10_AUTOSPEED_PURE,
  Op10AutospeedController,
  get_cruise_accel,
  normalize_op10_autospeed_mode,
  op10_should_stop,
)


def _make_sm(
  *,
  v_ego=15.0,
  desired_accel=0.5,
  should_stop=False,
  personality=None,
  plan_speed=17.0,
  yaw_rate=0.0,
):
  if personality is None:
    personality = log.LongitudinalPersonality.standard
  t = np.linspace(0.0, 10.0, 33)
  x = plan_speed * t
  vx = np.full_like(t, v_ego)
  yr = np.full_like(t, yaw_rate)
  model_v2 = SimpleNamespace(
    position=SimpleNamespace(t=t, x=x),
    velocity=SimpleNamespace(x=vx),
    orientationRate=SimpleNamespace(z=yr),
    action=SimpleNamespace(desiredAcceleration=desired_accel, shouldStop=should_stop),
  )
  return {
    'modelV2': model_v2,
    'carState': SimpleNamespace(vEgo=v_ego),
    'selfdriveState': SimpleNamespace(personality=personality),
  }


class TestOp10Autospeed(unittest.TestCase):
  def test_normalize_mode(self):
    self.assertEqual(normalize_op10_autospeed_mode(0), OP10_AUTOSPEED_OFF)
    self.assertEqual(normalize_op10_autospeed_mode(1), OP10_AUTOSPEED_HYBRID)
    self.assertEqual(normalize_op10_autospeed_mode(2), OP10_AUTOSPEED_PURE)
    self.assertEqual(normalize_op10_autospeed_mode("2"), OP10_AUTOSPEED_PURE)
    self.assertEqual(normalize_op10_autospeed_mode(None), OP10_AUTOSPEED_OFF)
    self.assertEqual(normalize_op10_autospeed_mode("invalid"), OP10_AUTOSPEED_OFF)
    self.assertEqual(normalize_op10_autospeed_mode(99), OP10_AUTOSPEED_OFF)

  def test_curve_speed_ramping(self):
    cs = CurveSpeed(dt=0.05)
    straight_sm = _make_sm(v_ego=20.0, yaw_rate=0.0)
    self.assertEqual(cs.update(straight_sm['modelV2'], roll=0.0), 0.0)

    # 20 m/s * 0.2 rad/s = 4.0 m/s^2 >= 2.8 m/s^2 -> 급커브 감속 오프셋 진입
    curve_sm = _make_sm(v_ego=20.0, yaw_rate=0.2)
    first = cs.update(curve_sm['modelV2'], roll=0.0)
    self.assertAlmostEqual(first, -MAX_OFFSET_JERK * 0.05, places=6)

    for _ in range(30):
      val = cs.update(curve_sm['modelV2'], roll=0.0)
    self.assertAlmostEqual(val, -MAX_ACCEL_OFFSET, places=6)

    cs.reset()
    self.assertEqual(cs.accel_offset, 0.0)

  def test_accel_boost_personalities_and_curve_gate(self):
    self.assertEqual(get_accel_boost(log.LongitudinalPersonality.relaxed), (0.0, 0.0))
    if hasattr(log.LongitudinalPersonality, 'moreRelaxed'):
      self.assertEqual(get_accel_boost(log.LongitudinalPersonality.moreRelaxed), (0.0, 0.0))
    self.assertEqual(get_accel_boost(log.LongitudinalPersonality.standard), (0.15, 0.1))
    self.assertEqual(get_accel_boost(log.LongitudinalPersonality.aggressive), (0.3, 0.2))

    boost = AccelBoost(dt=0.05)
    sm = _make_sm(v_ego=10.0, plan_speed=15.0, desired_accel=0.8, personality=log.LongitudinalPersonality.standard)
    boosted = boost.update(sm, 0.8, curve_offset=0.0)
    self.assertGreater(boosted, 0.8)

    # 커브 감속 중에는 게이트가 0으로 닫혀 부스트가 적용되지 않아야 함
    boost.reset()
    no_boost = boost.update(sm, 0.8, curve_offset=-0.2)
    self.assertAlmostEqual(no_boost, 0.8, places=6)

  def test_op10_controller_selects_min_candidate_and_hybrid_ceiling(self):
    ctrl = Op10AutospeedController(init_a=0.0, dt=0.05)
    # 1) E2E가 빨간불 등으로 감속(-1.2)을 요구하면 E2E가 선택됨
    sm_red = _make_sm(v_ego=10.0, plan_speed=8.0, desired_accel=-1.2)
    res_red = ctrl.compute(
      sm_red,
      v_ego=10.0,
      v_cruise=20.0,
      v_desired=10.0,
      prev_a_target=0.0,
      output_a_target_mpc=0.5,
      mpc_source='cruise',
      output_should_stop_mpc=False,
    )
    self.assertEqual(res_red.source, 'e2e')
    self.assertAlmostEqual(res_red.a_target, -1.2, places=3)

    # 2) 혼합 모드: vNAVI로 v_cruise 상한이 낮아지면 cruise가 상한 제한
    ctrl.reset(0.0)
    sm_clear = _make_sm(v_ego=20.0, plan_speed=22.0, desired_accel=0.6)
    res_vnavi = ctrl.compute(
      sm_clear,
      v_ego=20.0,
      v_cruise=15.0,
      v_desired=20.0,
      prev_a_target=0.0,
      output_a_target_mpc=0.8,
      mpc_source='cruise',
      output_should_stop_mpc=False,
    )
    self.assertEqual(res_vnavi.source, 'cruise')
    self.assertLess(res_vnavi.a_target, 0.0)

    # 3) 혼합 모드: 컷인/앞앞차 안전 상한(-1.5)이 더 강한 감속을 요구하면 우선 적용
    res_safety = ctrl.compute(
      sm_clear,
      v_ego=20.0,
      v_cruise=25.0,
      v_desired=20.0,
      prev_a_target=0.0,
      output_a_target_mpc=0.5,
      mpc_source='lead0',
      output_should_stop_mpc=False,
      safety_accel_ceiling=-1.5,
    )
    self.assertAlmostEqual(res_safety.a_target, -1.5, places=6)
    self.assertEqual(res_safety.source, 'lead0')

  def test_should_stop_and_force_decel(self):
    self.assertTrue(op10_should_stop(0.2, 0.05))
    self.assertFalse(op10_should_stop(0.5, 0.0))
    self.assertFalse(op10_should_stop(0.2, 0.2))

    a_cruise = get_cruise_accel(0.0, 10.0, 0.0, 0.0, dt=0.05, a_min=-1.2)
    self.assertLess(a_cruise, 0.0)


if __name__ == "__main__":
  unittest.main()

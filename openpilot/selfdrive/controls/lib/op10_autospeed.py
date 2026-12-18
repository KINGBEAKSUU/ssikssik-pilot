"""순정 openpilot 1.0 Autospeed 종방향 제어 보조 모듈.

3단 모드 설정(`Op10AutospeedMode`):
  0 (OP10_AUTOSPEED_OFF):    기존 씩씩파일럿 그대로 동작
  1 (OP10_AUTOSPEED_HYBRID): 순정 1.0 Autospeed + 씩씩 vNAVI 속도 상한·안전 감속 연동
  2 (OP10_AUTOSPEED_PURE):   순정 1.0 Autospeed 전용 (씩씩 가감속·조향 보정 미개입)
"""

from dataclasses import dataclass

import numpy as np

from opendbc.car.interfaces import ACCEL_MAX, ACCEL_MIN
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib.accel_boost import AccelBoost
from openpilot.selfdrive.controls.lib.curve_speed import CurveSpeed

OP10_AUTOSPEED_OFF = 0
OP10_AUTOSPEED_HYBRID = 1
OP10_AUTOSPEED_PURE = 2

J_CRUISE_VALS = [1.6, 1.2, 0.8, 0.6]
J_CRUISE_BP = [0.0, 10.0, 25.0, 40.0]
A_CRUISE_MIN = -0.5
A_FORCE_DECEL_MIN = -1.2


def normalize_op10_autospeed_mode(value) -> int:
  try:
    mode = int(value)
  except (TypeError, ValueError):
    return OP10_AUTOSPEED_OFF
  if mode in (OP10_AUTOSPEED_OFF, OP10_AUTOSPEED_HYBRID, OP10_AUTOSPEED_PURE):
    return mode
  return OP10_AUTOSPEED_OFF


def read_op10_autospeed_mode(params) -> int:
  try:
    return normalize_op10_autospeed_mode(params.get_int("Op10AutospeedMode"))
  except Exception:
    return OP10_AUTOSPEED_OFF


def op10_should_stop(v_ego: float, a_target: float) -> bool:
  return bool(v_ego < 0.3 and a_target < 0.1)


def get_cruise_accel(v_cruise: float, v_ego: float, a_cruise_prev: float, a_target_prev: float,
                     dt: float, a_min: float = A_CRUISE_MIN) -> float:
  target_accel = np.clip(v_cruise - v_ego, a_min, ACCEL_MAX)
  j_cruise = np.interp(v_ego, J_CRUISE_BP, J_CRUISE_VALS)
  target_accel = float(np.clip(
    target_accel,
    min(a_cruise_prev, a_target_prev) - j_cruise * dt,
    a_cruise_prev + j_cruise * dt,
  ))
  return target_accel


@dataclass(frozen=True)
class Op10AutospeedResult:
  a_target: float
  source: str
  should_stop: bool
  curve_offset: float
  a_cruise: float
  a_e2e: float


class Op10AutospeedController:
  def __init__(self, init_a: float = 0.0, dt: float = DT_MDL):
    self.dt = dt
    self.accel_boost = AccelBoost(dt=dt)
    self.curve_speed = CurveSpeed(dt=dt)
    self.a_cruise = float(init_a)

  def reset(self, a_init: float = 0.0) -> None:
    self.a_cruise = float(a_init)
    self.accel_boost.reset()
    self.curve_speed.reset()

  def compute(
    self,
    sm,
    *,
    v_ego: float,
    v_cruise: float,
    v_desired: float,
    prev_a_target: float,
    output_a_target_mpc: float,
    mpc_source: str,
    output_should_stop_mpc: bool,
    roll: float = 0.0,
    force_decel: bool = False,
    safety_accel_ceiling: float | None = None,
  ) -> Op10AutospeedResult:
    v_cruise_eff = 0.0 if force_decel else v_cruise
    a_cruise_min = A_FORCE_DECEL_MIN if force_decel else A_CRUISE_MIN

    curve_offset = self.curve_speed.update(sm['modelV2'], roll)
    output_a_target_e2e = sm['modelV2'].action.desiredAcceleration + curve_offset
    output_should_stop_e2e = bool(sm['modelV2'].action.shouldStop)

    self.a_cruise = get_cruise_accel(
      v_cruise_eff, v_desired, self.a_cruise, prev_a_target, self.dt, a_cruise_min,
    )
    cruise_should_stop = op10_should_stop(v_ego, self.a_cruise)

    output_a_target_e2e = float(self.accel_boost.update(sm, output_a_target_e2e, curve_offset))

    candidates = [
      (float(output_a_target_mpc), mpc_source, bool(output_should_stop_mpc)),
      (float(self.a_cruise), 'cruise', cruise_should_stop),
      (float(output_a_target_e2e), 'e2e', output_should_stop_e2e),
    ]
    if safety_accel_ceiling is not None:
      ceiling = float(safety_accel_ceiling)
      candidates.append((ceiling, mpc_source, op10_should_stop(v_ego, ceiling)))

    output_a_target, source, _ = min(candidates, key=lambda c: c[0])
    output_should_stop = any(stop for _, _, stop in candidates)
    output_a_target = float(np.clip(output_a_target, ACCEL_MIN, ACCEL_MAX))

    return Op10AutospeedResult(
      a_target=output_a_target,
      source=source,
      should_stop=output_should_stop,
      curve_offset=curve_offset,
      a_cruise=float(self.a_cruise),
      a_e2e=float(output_a_target_e2e),
    )

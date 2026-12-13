import json
from types import SimpleNamespace

from openpilot.selfdrive.ssikssik.ssikssik_man import (
  SsikssikMan,
  SSIKSSIK_CAN_ERROR_TMUX_DELAY_SECONDS,
  SSIKSSIK_EXCEPTION_TMUX_REASONS,
  ssikssik_can_error,
  ssikssik_can_error_sources,
  ssikssik_can_error_send_ready,
)


def test_spi_error_requests_tmux_capture():
  assert "spi_error" in SSIKSSIK_EXCEPTION_TMUX_REASONS


def test_egpu_error_requests_tmux_capture():
  assert "egpu_error" in SSIKSSIK_EXCEPTION_TMUX_REASONS


def test_can_error_send_waits_for_five_seconds_after_detection():
  detected_at = 100.0

  assert not ssikssik_can_error_send_ready(None, detected_at + 10.0, True)
  assert not ssikssik_can_error_send_ready(detected_at, detected_at + SSIKSSIK_CAN_ERROR_TMUX_DELAY_SECONDS - 0.01, True)
  assert ssikssik_can_error_send_ready(detected_at, detected_at + SSIKSSIK_CAN_ERROR_TMUX_DELAY_SECONDS, True)


def test_can_error_send_is_canceled_offroad():
  assert not ssikssik_can_error_send_ready(100.0, 110.0, False)


def test_can_error_ignores_mock_car():
  invalid_car_state = SimpleNamespace(canTimeout=False, canValid=False)
  radar_state = SimpleNamespace(radarErrors=SimpleNamespace(canError=False))

  assert not ssikssik_can_error("MOCK", True, invalid_car_state, True, radar_state)
  assert not ssikssik_can_error(b"MOCK", True, invalid_car_state, True, radar_state)


def test_can_error_detects_car_and_radar_errors():
  valid_car_state = SimpleNamespace(canTimeout=False, canValid=True)
  invalid_car_state = SimpleNamespace(canTimeout=False, canValid=False)
  radar_ok = SimpleNamespace(radarErrors=SimpleNamespace(canError=False))
  radar_error = SimpleNamespace(radarErrors=SimpleNamespace(canError=True))

  assert ssikssik_can_error("HYUNDAI_SONATA", True, invalid_car_state, True, radar_ok)
  assert ssikssik_can_error("HYUNDAI_SONATA", True, valid_car_state, True, radar_error)
  assert not ssikssik_can_error("HYUNDAI_SONATA", False, invalid_car_state, False, radar_error)


def test_can_error_ignores_stale_previous_onroad_state():
  stale_invalid_car_state = SimpleNamespace(canTimeout=True, canValid=False)
  stale_radar_error = SimpleNamespace(radarErrors=SimpleNamespace(canError=True))

  assert ssikssik_can_error_sources(
    "HYUNDAI_SONATA", False, stale_invalid_car_state, False, stale_radar_error,
  ) == (False, False)


def test_external_navigation_discovery_preserves_wire_keys():
  manager = SimpleNamespace(
    params=SimpleNamespace(get=lambda _: "test", get_bool=lambda _: False),
    navi_points_active=True, ip_address="192.0.2.1", ssikssik_man_port=7713, ssikssik_navi_http_port=7714,
    ssikssik_serv=SimpleNamespace(xDistToTurn=100, xSpdDist=50),
  )
  payload = json.loads(SsikssikMan.make_send_message(manager))
  assert payload["Carrot2"] == "test"
  assert payload["CarrotRouteActive"] is True
  assert payload["log_carrot"] == ""
  assert (payload["tbt_dist"], payload["sdi_dist"]) == (100, 50)

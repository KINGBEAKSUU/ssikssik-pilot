from openpilot.cereal import car
from openpilot.cereal import messaging
from openpilot.cereal.messaging import SubMaster, PubMaster
from openpilot.selfdrive.ui.soundd import (
  SELFDRIVE_STATE_TIMEOUT,
  Soundd,
  check_selfdrive_timeout_alert,
  linear_resample,
  resolve_sound_path,
  sound_list,
  dm_warning_volume,
)

import os
import logging
import time
import wave
import numpy as np
import pytest
from types import SimpleNamespace

from openpilot.common.basedir import BASEDIR

AudibleAlert = car.CarControl.HUDControl.AudibleAlert


class _SoundSubMaster:
  def __init__(self, countdown, *, selfdrive_updated=False, ssikssik_updated=True):
    self.updated = {"selfdriveState": selfdrive_updated, "carrotMan": ssikssik_updated}
    self.services = {
      "selfdriveState": SimpleNamespace(alertSound=SimpleNamespace(raw=AudibleAlert.none), alertType=""),
      "carrotMan": SimpleNamespace(leftSec=countdown),
    }

  def __getitem__(self, service):
    return self.services[service]


class TestSoundd:
  @pytest.fixture(autouse=True)
  def local_logging(self, monkeypatch):
    monkeypatch.setattr('openpilot.selfdrive.ui.soundd.cloudlog', logging.getLogger('test.soundd'))

  @pytest.mark.parametrize('name', ['driverDistracted', 'driverUnresponsive'])
  @pytest.mark.parametrize('volume', [0., 0.05, 0.69, 0.7, 0.85, 1., 1.5])
  @pytest.mark.parametrize('stage', [2, 3])
  def test_dm_warning_gain_reaches_pcm_even_with_user_mute(self, name, volume, stage):
    soundd = Soundd.__new__(Soundd)
    alert = AudibleAlert.promptDistracted if stage == 2 else AudibleAlert.warningImmediate
    soundd.current_alert = AudibleAlert.none
    soundd.current_alert_type = ''
    soundd.current_sound_frame = 0
    soundd.current_volume = volume
    samples = np.array([0.1, -0.3, 0.2, -0.4], dtype=np.float32)
    soundd.loaded_sounds = {alert: samples}
    sm = _SoundSubMaster(0, selfdrive_updated=True)
    sm['selfdriveState'].alertSound.raw = alert
    sm['selfdriveState'].alertType = f'{name}{stage}/permanent'
    soundd.get_audible_alert(sm)
    expected = max(0.7, volume) if stage == 2 else 1.
    np.testing.assert_allclose(soundd.get_sound_data(4), samples * expected)

  @pytest.mark.parametrize('volume', [0., 0.2, 0.9, 1.5])
  @pytest.mark.parametrize('alert', [AudibleAlert.promptDistracted, AudibleAlert.warningImmediate, AudibleAlert.prompt])
  def test_non_dm_sounds_keep_normal_volume(self, volume, alert):
    assert dm_warning_volume(alert, '', volume) == volume
    assert dm_warning_volume(alert, 'controlsMismatch/immediateDisable', volume) == volume
    assert dm_warning_volume(alert, 'driverDistracted1/permanent', volume) == volume

  def test_reused_wav_and_navigation_do_not_inherit_dm_gain(self):
    soundd = Soundd.__new__(Soundd)
    soundd.current_alert = AudibleAlert.none
    soundd.current_alert_type = ''
    soundd.current_sound_frame = 0
    soundd.loaded_sounds = {AudibleAlert.promptDistracted: np.ones(4, dtype=np.float32)}
    soundd.current_volume = 0.1
    soundd.ssikssik_count_down = 100
    soundd.update_alert(AudibleAlert.promptDistracted, 'driverDistracted2/permanent')
    soundd.update_alert(AudibleAlert.none)
    # Still finish the existing sound using its original DM floor.
    np.testing.assert_allclose(soundd.get_sound_data(4), .7)
    sm = _SoundSubMaster(11)
    sm['selfdriveState'].alertType = 'driverDistracted2/permanent'
    soundd.get_audible_alert(sm)
    assert soundd.current_alert_type == ''
    np.testing.assert_allclose(soundd.get_sound_data(4), .1)

  def test_countdown_reacts_to_ssikssik_man_update_without_selfdrive_update(self):
    soundd = Soundd.__new__(Soundd)
    soundd.ssikssik_count_down = 100
    soundd.current_alert = AudibleAlert.none
    soundd.current_sound_frame = 0
    soundd.loaded_sounds = {AudibleAlert.audio10: [0] * 10}

    soundd.get_audible_alert(_SoundSubMaster(10))

    assert soundd.ssikssik_count_down == 10
    assert soundd.current_alert == AudibleAlert.audio10

  def test_countdown_reset_allows_same_number_for_next_camera(self):
    soundd = Soundd.__new__(Soundd)
    soundd.ssikssik_count_down = 5
    soundd.current_alert = AudibleAlert.audio5
    soundd.current_sound_frame = 10
    soundd.loaded_sounds = {AudibleAlert.audio5: [0] * 10}

    soundd.get_audible_alert(_SoundSubMaster(100))
    assert soundd.ssikssik_count_down == 100
    assert soundd.current_alert == AudibleAlert.none

    soundd.get_audible_alert(_SoundSubMaster(5))
    assert soundd.ssikssik_count_down == 5
    assert soundd.current_alert == AudibleAlert.audio5

  def test_missing_sound_asset_falls_back_to_english_prompt(self, tmp_path):
    sound_dir = tmp_path / "sounds"
    fallback_dir = tmp_path / "sounds_eng"
    sound_dir.mkdir()
    fallback_dir.mkdir()
    prompt_path = fallback_dir / "prompt.wav"
    prompt_path.touch()

    assert resolve_sound_path(str(sound_dir), str(fallback_dir), "missing.wav") == str(prompt_path)

  def test_radar_alert_sound_assets(self):
    expected = {
      AudibleAlert.radarCutin: ("prompt.wav", 1.506),
      AudibleAlert.systemReady: ("prompt.wav", 1.506),
    }
    sound_dir = os.path.join(BASEDIR, "openpilot", "selfdrive", "assets", "sounds_eng")

    for alert, (filename, duration) in expected.items():
      assert sound_list[alert][:2] == (filename, 1)
      with wave.open(os.path.join(sound_dir, filename), "rb") as sound:
        assert sound.getnchannels() == 1
        assert sound.getsampwidth() == 2
        assert sound.getframerate() == 48000
        assert abs(sound.getnframes() / sound.getframerate() - duration) < 0.001

  @pytest.mark.parametrize('name', ['autoOvertake', 'autoOvertakeReturn', 'keepRightLane'])
  def test_overtake_chimes_once_and_yields_to_warnings(self, name):
    from openpilot.selfdrive.selfdrived.alertmanager import AlertManager
    from openpilot.selfdrive.selfdrived.events import Events, EventName, ET

    events, manager = Events(), AlertManager()
    soundd = Soundd.__new__(Soundd)
    soundd.current_alert = AudibleAlert.none
    soundd.current_sound_frame = 0
    soundd.current_volume = 1.
    soundd.loaded_sounds = {AudibleAlert.prompt: np.ones(4, dtype=np.float32)}
    chimes = 0
    events.add(EventName.preLaneChangeLeft if name == 'autoOvertake' else EventName.preLaneChangeRight)
    manager.add_many(0, events.create_alerts([ET.WARNING]))
    for frame in range(1, 161):
      events.clear()
      events.add_lane_change(getattr(EventName, name), chime=True)
      if frame == 30:
        events.add(EventName.laneChangeBlocked)
      manager.add_many(frame, events.create_alerts([ET.WARNING]))
      manager.process_alerts(frame, set())
      alert = manager.current_alert
      if frame == 1:
        assert alert.alert_type == f'{name}/warning'
        assert alert.audible_alert == AudibleAlert.prompt
      if frame == 30:
        assert alert.alert_type == 'laneChangeBlocked/warning'
      if alert.alert_type == f'{name}/warning':
        soundd.update_alert(alert.audible_alert, alert.alert_type)
        chimes += int(soundd.get_sound_data(4).any())
    assert chimes == 1
    assert alert.alert_type == f'{name}/warning'
    assert alert.audible_alert == AudibleAlert.none

  @pytest.mark.parametrize('name', ['autoOvertake', 'autoOvertakeReturn', 'keepRightLane'])
  def test_recovered_lane_notice_replaces_generic_lane_change_without_sound(self, name):
    from openpilot.selfdrive.selfdrived.alertmanager import AlertManager
    from openpilot.selfdrive.selfdrived.events import Events, EventName, ET, AlertSize

    events, manager = Events(), AlertManager()
    events.add_lane_change(None, chime=False)
    manager.add_many(0, events.create_alerts([ET.WARNING]))
    events.clear()
    events.add_lane_change(getattr(EventName, name), chime=False)
    manager.add_many(1, events.create_alerts([ET.WARNING]))
    manager.process_alerts(1, set())
    assert manager.current_alert.alert_type == f'{name}/warning'
    assert manager.current_alert.alert_size == AlertSize.small
    assert manager.current_alert.audible_alert == AudibleAlert.none

  def test_ready_chime_plays_once_and_warning_interrupts_it(self):
    soundd = Soundd.__new__(Soundd)
    soundd.current_alert = AudibleAlert.none
    soundd.current_alert_type = ''
    soundd.current_sound_frame = 0
    soundd.current_volume = 0.2
    soundd.loaded_sounds = {
      AudibleAlert.systemReady: np.ones(4, dtype=np.float32),
      AudibleAlert.warningImmediate: np.ones(4, dtype=np.float32),
    }
    soundd.update_alert(AudibleAlert.systemReady, 'systemReady/permanent')
    soundd.update_alert(AudibleAlert.none)
    np.testing.assert_allclose(soundd.get_sound_data(4), .2)
    np.testing.assert_allclose(soundd.get_sound_data(4), 0.)
    soundd.update_alert(AudibleAlert.none)
    soundd.update_alert(AudibleAlert.systemReady, 'systemReady/permanent')
    soundd.get_sound_data(1)
    soundd.update_alert(AudibleAlert.warningImmediate, 'driverDistracted3/permanent')
    np.testing.assert_allclose(soundd.get_sound_data(4), 1.)

  def test_completed_one_shot_alert_returns_to_none(self):
    soundd = Soundd.__new__(Soundd)
    soundd.current_alert = AudibleAlert.radarCutin
    soundd.current_sound_frame = 10
    soundd.loaded_sounds = {AudibleAlert.radarCutin: [0] * 10}

    soundd.update_alert(AudibleAlert.none)

    assert soundd.current_alert == AudibleAlert.none
    assert soundd.current_sound_frame == 0

  def test_navigation_countdown_waits_for_lane_sentence_but_uses_latest_count(self):
    soundd = Soundd.__new__(Soundd)
    soundd.current_alert = AudibleAlert.laneChange
    soundd.current_alert_type = 'audioLaneChange/warning'
    soundd.current_sound_frame = 0
    soundd.current_volume = 1.
    soundd.ssikssik_count_down = 100
    samples = np.ones(100, dtype=np.float32)
    soundd.loaded_sounds = {AudibleAlert.laneChange: samples, AudibleAlert.audio5: samples}
    soundd.get_sound_data(20)  # The short selfdrive event has already ended.
    soundd.get_audible_alert(_SoundSubMaster(7))
    assert soundd.current_alert == AudibleAlert.laneChange
    assert soundd.current_sound_frame == 20
    soundd.get_sound_data(80)
    soundd.get_audible_alert(_SoundSubMaster(5))
    assert soundd.current_alert == AudibleAlert.audio5
    assert soundd.ssikssik_count_down == 5

  def test_urgent_alert_still_interrupts_lane_sentence(self):
    soundd = Soundd.__new__(Soundd)
    soundd.current_alert = AudibleAlert.laneChange
    soundd.current_alert_type = 'audioLaneChange/warning'
    soundd.current_sound_frame = 20
    soundd.ssikssik_count_down = 100
    soundd.loaded_sounds = {AudibleAlert.laneChange: [0] * 100, AudibleAlert.warningImmediate: [0] * 100}
    sm = _SoundSubMaster(7)
    sm['selfdriveState'].alertSound = SimpleNamespace(raw=AudibleAlert.warningImmediate)
    sm['selfdriveState'].alertType = 'driverDistracted3/permanent'
    soundd.get_audible_alert(sm)
    assert soundd.current_alert == AudibleAlert.warningImmediate
    assert soundd.current_sound_frame == 0

  def test_unsupported_alert_is_ignored(self):
    soundd = Soundd.__new__(Soundd)
    soundd.current_alert = AudibleAlert.none
    soundd.current_sound_frame = 0
    soundd.loaded_sounds = {}

    soundd.update_alert(AudibleAlert.radarStationaryLead)

    assert soundd.current_alert == AudibleAlert.none

  def test_check_selfdrive_timeout_alert(self):
    sm = SubMaster(['selfdriveState'])
    pm = PubMaster(['selfdriveState'])

    for _ in range(100):
      cs = messaging.new_message('selfdriveState')
      cs.selfdriveState.enabled = True

      pm.send("selfdriveState", cs)

      time.sleep(0.01)

      sm.update(0)

      assert not check_selfdrive_timeout_alert(sm)

    for _ in range(SELFDRIVE_STATE_TIMEOUT * 110):
      sm.update(0)
      time.sleep(0.01)

    assert check_selfdrive_timeout_alert(sm)

  # TODO: add test with micd for checking that soundd actually outputs sounds


@pytest.mark.parametrize("rate", [16000, 24000, 44100, 48000])
def test_original_sample_rate_conversion(rate):
  samples = np.array([500, -300, 400, -20, 130], dtype=np.int16)
  ratio = 48000 / rate
  expected = []
  for i in range(int(len(samples) * ratio)):
    pos = i / ratio
    lo = int(pos)
    hi = min(lo + 1, len(samples) - 1)
    expected.append(samples[lo] * (hi - pos) + samples[hi] * (pos - lo))
  np.testing.assert_array_equal(linear_resample(samples, rate, 48000), samples if rate == 48000 else np.float32(expected))


def test_sound_pack_switch_waits_for_active_warning(monkeypatch):
  from openpilot.selfdrive.ui import soundd

  monkeypatch.setattr(soundd, "cloudlog", logging.getLogger("test.soundd"))
  monkeypatch.setattr(soundd, "read_sound_language_setting", lambda params: "ko")
  monkeypatch.setattr(soundd, "read_sound_pack_settings", lambda params: (1, 1))
  player = Soundd()
  player.update_alert(AudibleAlert.warningImmediate, "driverDistracted3/permanent")
  player.get_sound_data(256)
  old = player.loaded_sounds
  monkeypatch.setattr(soundd, "read_sound_pack_settings", lambda params: (2, 5))
  player.update_language()
  assert player.loaded_sounds is old
  assert player.current_sound_frame == 256
  np.testing.assert_array_equal(player.get_sound_data(512), old[AudibleAlert.warningImmediate][256:768])

  player.get_sound_data(len(old[AudibleAlert.warningImmediate]) - 768)
  player.update_alert(AudibleAlert.none)
  player.next_language_check_time = 0.
  player.update_language()
  assert (player.tts_pack, player.chime_pack) == (2, 5)
  assert set(player.loaded_sounds) == set(sound_list)
  assert not np.array_equal(old[AudibleAlert.laneChange], player.loaded_sounds[AudibleAlert.laneChange])
  assert not np.array_equal(old[AudibleAlert.prompt], player.loaded_sounds[AudibleAlert.prompt])
  for alert in (AudibleAlert.warningImmediate, AudibleAlert.warningSoft, AudibleAlert.promptDistracted):
    np.testing.assert_array_equal(player.loaded_sounds[alert], old[alert])


@pytest.mark.parametrize("damage", ["missing", "header", "truncated", "silent"])
def test_unusable_pack_asset_falls_back_to_original(tmp_path, monkeypatch, damage):
  from openpilot.selfdrive.ui import soundd

  monkeypatch.setattr(soundd, "cloudlog", logging.getLogger("test.soundd"))
  monkeypatch.setattr(soundd, "BASEDIR", str(tmp_path))
  monkeypatch.setattr(soundd, "sound_list", {AudibleAlert.prompt: ("prompt.wav", 1, 1.)})
  root = tmp_path / "openpilot/selfdrive/assets"
  base, pack = root / "sounds/prompt.wav", root / "sounds_chime_v1/prompt.wav"
  for path in (base, pack):
    path.parent.mkdir(parents=True)
    with wave.open(str(path), "wb") as out:
      out.setparams((1, 2, 48000, 0, "NONE", ""))
      out.writeframes(np.full(16, 8192 if path == base else 0, dtype="<i2").tobytes())
  if damage == "missing":
    pack.unlink()
  elif damage == "header":
    pack.write_bytes(b"bad header")
  elif damage == "truncated":
    pack.write_bytes(base.read_bytes()[:-4])
  player = Soundd.__new__(Soundd)
  player.lang, player.tts_pack, player.chime_pack = "ko", 0, 1
  player.load_sounds()
  np.testing.assert_array_equal(player.loaded_sounds[AudibleAlert.prompt], np.full(16, 0.25))


@pytest.mark.parametrize("alert,tail", [(AudibleAlert.prompt, [0, 0, 0]), (AudibleAlert.warningImmediate, [1, 2, 3])])
def test_callback_respects_sound_boundary(alert, tail):
  player = Soundd.__new__(Soundd)
  player.loaded_sounds = {alert: np.arange(1, 6, dtype=np.float32)}
  player.current_alert, player.current_alert_type = alert, ""
  player.current_volume, player.current_sound_frame = 1., 3
  np.testing.assert_array_equal(player.get_sound_data(5), [4, 5, *tail])

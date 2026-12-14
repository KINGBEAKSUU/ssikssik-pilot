"""TTS·알림음 사운드 팩 모듈, WAV 무결성 및 설정·웹 정합성 회귀 테스트."""
import json
import os
import wave
from pathlib import Path
from unittest.mock import Mock

import pytest

from openpilot.selfdrive.ui.sound_packs import (
  ALLOWED_SOUND_DIRS,
  BASE_SOUND_DIRS,
  CHIME_FILES,
  CHIME_PACK_DIRS,
  STOCK_WARNING_FILES,
  TTS_PACK_DIRS,
  read_sound_pack_settings,
  resolve_sound_pack_directories,
  resolve_sound_pack_override,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
OPENPILOT_DIR = REPO_ROOT / "openpilot"
ASSETS_DIR = OPENPILOT_DIR / "selfdrive" / "assets"


def test_read_sound_pack_settings_normal_and_fallback():
  params = Mock()
  params.get_int.side_effect = lambda key: {"SoundTtsPack": 2, "SoundChimePack": 5}[key]
  assert read_sound_pack_settings(params) == (2, 5)

  # 범위 밖 값은 안전하게 0(원본)으로 폴백
  params.get_int.side_effect = lambda key: {"SoundTtsPack": 99, "SoundChimePack": -1}[key]
  assert read_sound_pack_settings(params) == (0, 0)

  # 예외 발생 시에도 0(원본)으로 폴백
  params.get_int.side_effect = RuntimeError("missing key")
  assert read_sound_pack_settings(params) == (0, 0)


@pytest.mark.parametrize("tts_pack,expected_tts", [
  (0, "sounds"),
  (1, "sounds_tts_clova"),
  (2, "sounds_tts_gemini"),
])
@pytest.mark.parametrize("chime_pack,expected_chime", [
  (0, "sounds"),
  (1, "sounds_chime_v1"),
  (2, "sounds_chime_v2"),
  (3, "sounds_chime_tesla"),
  (4, "sounds_chime_cadillac"),
  (5, "sounds_chime_apple"),
])
def test_resolve_directories_korean_all_combinations(tts_pack, expected_tts, chime_pack, expected_chime):
  assert resolve_sound_pack_directories("sounds", tts_pack, chime_pack) == (
    "sounds",
    expected_tts,
    expected_chime,
  )


@pytest.mark.parametrize("base_dir", ["sounds_eng", "sounds_chs"])
def test_resolve_directories_non_korean_keeps_base_tts_and_applies_chime(base_dir):
  assert resolve_sound_pack_directories(base_dir, 2, 3) == (base_dir, base_dir, "sounds_chime_tesla")
  assert resolve_sound_pack_directories(base_dir, 1, 0) == (base_dir, base_dir, base_dir)


def test_resolve_override_separates_chime_and_tts_and_falls_back():
  chime_path = resolve_sound_pack_override(str(ASSETS_DIR), "sounds", "engage.wav", tts_pack=2, chime_pack=3)
  assert chime_path == os.path.join(str(ASSETS_DIR), "sounds_chime_tesla", "engage.wav")

  tts_path = resolve_sound_pack_override(str(ASSETS_DIR), "sounds", "audio_lane_change.wav", tts_pack=2, chime_pack=3)
  assert tts_path == os.path.join(str(ASSETS_DIR), "sounds_tts_gemini", "audio_lane_change.wav")

  # 원본(0) 선택 또는 미존재 파일은 None(기본 폴백)
  assert resolve_sound_pack_override(str(ASSETS_DIR), "sounds", "engage.wav", tts_pack=2, chime_pack=0) is None
  assert resolve_sound_pack_override(str(ASSETS_DIR), "sounds", "nonexistent_file.wav", tts_pack=2, chime_pack=3) is None


@pytest.mark.parametrize("pack_dir", [*TTS_PACK_DIRS.values(), *CHIME_PACK_DIRS.values()])
def test_all_pack_wav_files_are_valid_16bit_pcm(pack_dir):
  folder = ASSETS_DIR / pack_dir
  assert folder.is_dir(), f"Missing sound pack folder: {folder}"
  wavs = sorted(folder.glob("*.wav"))
  assert len(wavs) > 0, f"No WAV files in {folder}"
  for wav_path in wavs:
    with wave.open(str(wav_path), "r") as wf:
      assert wf.getsampwidth() == 2, f"{wav_path.name}: expected 16-bit PCM"
      assert wf.getnchannels() in (1, 2), f"{wav_path.name}: expected mono or stereo"
      assert wf.getnframes() > 0, f"{wav_path.name}: empty WAV"
      frames = wf.readframes(wf.getnframes())
      assert len(frames) == wf.getnframes() * wf.getnchannels() * wf.getsampwidth(), wav_path
      assert any(frames), f"{wav_path.name}: silent WAV"


@pytest.mark.parametrize("tts_dir", TTS_PACK_DIRS.values())
def test_tts_packs_cover_the_original_korean_announcements(tts_dir):
  originals = {path.name for path in (ASSETS_DIR / "sounds").glob("*.wav")}
  expected = originals - CHIME_FILES - STOCK_WARNING_FILES
  assert expected <= {path.name for path in (ASSETS_DIR / tts_dir).glob("*.wav")}


@pytest.mark.parametrize("chime_dir", CHIME_PACK_DIRS.values())
def test_chime_packs_cover_all_chime_files(chime_dir):
  folder = ASSETS_DIR / chime_dir
  missing = sorted(name for name in CHIME_FILES if not (folder / name).is_file())
  assert not missing, f"{chime_dir} missing chime files: {missing}"


def test_params_keys_settings_and_web_js_stay_in_sync():
  params_keys = (OPENPILOT_DIR / "common" / "params_keys.h").read_text(encoding="utf-8")
  assert '{"SoundTtsPack", {PERSISTENT, INT, "0"}}' in params_keys
  assert '{"SoundChimePack", {PERSISTENT, INT, "0"}}' in params_keys

  settings = json.loads((OPENPILOT_DIR / "selfdrive" / "ssikssik_settings.json").read_text(encoding="utf-8"))
  by_name = {item["name"]: item for item in settings["params"] if isinstance(item, dict) and "name" in item}

  tts_cfg = by_name["SoundTtsPack"]
  assert tts_cfg["min"] == 0 and tts_cfg["max"] == max(TTS_PACK_DIRS)
  for lang in ("ko", "en", "zh"):
    assert len(tts_cfg["options"][lang]) == max(TTS_PACK_DIRS) + 1

  chime_cfg = by_name["SoundChimePack"]
  assert chime_cfg["min"] == 0 and chime_cfg["max"] == max(CHIME_PACK_DIRS)
  assert chime_cfg["options"]["ko"][3:] == ["테슬라st", "캐딜락st", "애플st"]
  for lang in ("ko", "en", "zh"):
    assert len(chime_cfg["options"][lang]) == max(CHIME_PACK_DIRS) + 1

  web_sound_js = (OPENPILOT_DIR / "selfdrive" / "ssikssik" / "web" / "js" / "realtime" / "web_sound.js").read_text(encoding="utf-8")
  setting_js = (OPENPILOT_DIR / "selfdrive" / "ssikssik" / "web" / "js" / "pages" / "setting.js").read_text(encoding="utf-8")
  for dirname in ALLOWED_SOUND_DIRS:
    assert f'"{dirname}"' in web_sound_js, f"{dirname} missing in web_sound.js"
    if dirname not in BASE_SOUND_DIRS:
      assert f'"{dirname}"' in setting_js, f"{dirname} missing in setting.js"

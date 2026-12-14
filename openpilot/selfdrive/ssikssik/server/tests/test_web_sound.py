from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from openpilot.selfdrive.ssikssik.server.features import web_sound


@pytest.mark.asyncio
async def test_live_pack_updates_are_independent_and_keep_the_legacy_directory(monkeypatch):
  # Each tuple is one poll. An unchanged setting or an inactive TTS pack should not emit a duplicate.
  polls = iter([
    ("main_ko", 0, 0), ("main_ko", 1, 0), ("main_ko", 1, 0), ("main_ko", 1, 4),
    ("en", 1, 4), ("en", 2, 4), ("zh-CHS", 2, 4), ("ko", 2, 4),
  ])
  values = {}
  states = []
  ws = SimpleNamespace(closed=False)
  sm = Mock(valid={}, recv_time={}, updated={"selfdriveState": False, "carrotMan": False})

  def update(_timeout):
    lang, tts, chime = next(polls)
    values.update(LanguageSetting=lang, SoundLanguageSetting="auto", SoundTtsPack=tts, SoundChimePack=chime)

  async def record(state):
    states.append((state["soundDirectory"], state["ttsDirectory"], state["chimeDirectory"]))

  async def next_poll(_seconds):
    ws.closed = sm.update.call_count >= 8

  sm.update.side_effect = update
  ws.send_json = record
  params = Mock()
  params.get.side_effect = lambda key, **kwargs: values[key]
  params.get_int.side_effect = lambda key: values.get(key, 100)
  monkeypatch.setattr(web_sound, "Params", lambda: params)
  monkeypatch.setattr(web_sound, "_is_tizi", lambda: False)
  monkeypatch.setattr(web_sound, "messaging", SimpleNamespace(SubMaster=lambda services: sm))
  monkeypatch.setattr(web_sound, "time", SimpleNamespace(monotonic=lambda: sm.update.call_count))
  monkeypatch.setattr(web_sound, "asyncio", SimpleNamespace(sleep=next_poll))

  await web_sound._send_sound_states(ws)
  assert states == [
    ("sounds", "sounds", "sounds"),
    ("sounds", "sounds_tts_clova", "sounds"),
    ("sounds", "sounds_tts_clova", "sounds_chime_cadillac"),
    ("sounds_eng", "sounds_eng", "sounds_chime_cadillac"),
    ("sounds_chs", "sounds_chs", "sounds_chime_cadillac"),
    ("sounds", "sounds_tts_gemini", "sounds_chime_cadillac"),
  ]

import copy
import importlib.util
import json
import os
import random
import string
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw, ImageFont

from openpilot.cereal import log, car
from openpilot.cereal.messaging import SubMaster
from openpilot.common.basedir import BASEDIR
from openpilot.common.params import Params
import openpilot.selfdrive.selfdrived.events as events_module
from openpilot.selfdrive.selfdrived.events import Alert, EVENTS, ET
from openpilot.selfdrive.selfdrived.alertmanager import set_offroad_alert
from openpilot.selfdrive.test.process_replay.process_replay import CONFIGS
from openpilot.selfdrive.ui.translations.potools import extract_strings, parse_po
from openpilot.selfdrive.ui.update_translations import ALERTS_FILE, ALERT_TRANSLATION_CALL_ARGS
from openpilot.system import hardware
from openpilot.system.ui.lib.multilang import TRANSLATIONS_DIR

AlertSize = log.SelfdriveState.AlertSize

OFFROAD_ALERTS_PATH = os.path.join(BASEDIR, "openpilot/selfdrive/selfdrived/alerts_offroad.json")


def device_events(device, monkeypatch):
  # EVENTS is built at import time. Keep the device and its alert table local to this copy.
  spec = importlib.util.spec_from_file_location(f"events_{device}", events_module.__file__)
  assert spec is not None and spec.loader is not None
  module = importlib.util.module_from_spec(spec)
  with monkeypatch.context() as patch:
    patch.setattr(hardware, "HARDWARE", SimpleNamespace(get_device_type=lambda: device))
    spec.loader.exec_module(module)
  return module


class TestAlerts:

  @classmethod
  def setup_class(cls):
    with open(OFFROAD_ALERTS_PATH) as f:
      cls.offroad_alerts = json.loads(f.read())

      # Create fake objects for callback
      cls.CS = car.CarState.new_message()
      cls.CP = car.CarParams.new_message()
      cfg = [c for c in CONFIGS if c.proc_name == 'selfdrived'][0]
      cls.sm = SubMaster(cfg.pubs)

  def test_events_defined(self):
    # Ensure all events in capnp schema are defined in events.py
    events = log.OnroadEvent.EventName.schema.enumerants

    for name, e in events.items():
      if not name.endswith("DEPRECATED"):
        fail_msg = f"{name} @{e} not in EVENTS"
        assert e in EVENTS.keys(), fail_msg

  # The bare "tici" test ID is reserved for hardware-only tests in conftest.py.
  @pytest.mark.parametrize("device", ["tici", "mici"], ids=["standard-screen", "c4-screen"])
  def test_alerts_translated_at_creation(self, device, monkeypatch):
    module = device_events(device, monkeypatch)
    event_name = log.OnroadEvent.EventName.startup
    source_alert = module.EVENTS[event_name][ET.PERMANENT]
    original = source_alert.alert_text_1, source_alert.alert_text_2
    # C4 applies its presentation text before translation and has no startup subtitle.
    expected = ("언제든지 운전대를 잡을 준비를 하세요", "") if device == "mici" else original
    if device == "tici":
      assert all(original)
    monkeypatch.setattr(module, "tr", lambda text: f"translated:{text}" if text else text)

    events = module.Events()
    events.add(event_name)
    translated_alert, = events.create_alerts([ET.PERMANENT])

    assert translated_alert is not source_alert
    assert translated_alert.alert_text_1 == f"translated:{expected[0]}"
    assert translated_alert.alert_text_2 == (f"translated:{expected[1]}" if expected[1] else "")
    assert (source_alert.alert_text_1, source_alert.alert_text_2) == original

  def test_alert_translation_catalogs_complete(self):
    alert_entries = extract_strings([ALERTS_FILE], BASEDIR, ALERT_TRANSLATION_CALL_ARGS)
    alert_sources = {entry.msgid for entry in alert_entries}
    formatter = string.Formatter()

    for language in ("ko", "zh-CHS"):
      _, entries = parse_po(TRANSLATIONS_DIR / f"app_{language}.po")
      catalog = {entry.msgid: entry for entry in entries}
      assert not (missing := alert_sources - catalog.keys()), f"{language} missing alert translations: {sorted(missing)}"

      untranslated = {
        source for source in alert_sources
        if not catalog[source].msgstr and not any(catalog[source].msgstr_plural.values())
      }
      assert not untranslated, f"{language} has untranslated alerts: {sorted(untranslated)}"

      for source in alert_sources:
        source_fields = {field for _, field, _, _ in formatter.parse(source) if field}
        translations = ([catalog[source].msgstr] if catalog[source].msgstr else catalog[source].msgstr_plural.values())
        for translation in translations:
          translated_fields = {field for _, field, _, _ in formatter.parse(translation) if field}
          assert source_fields == translated_fields, f"{language} placeholder mismatch: {source!r} -> {translation!r}"

  def test_no_legacy_event_source_swapping(self):
    launch_script = os.path.join(BASEDIR, "launch_chffrplus.sh")
    with open(launch_script, encoding="utf-8") as f:
      launch_source = f.read()

    for filename in ("events_ko.py", "events_zh.py", "events_en.py"):
      assert filename not in launch_source
      assert not os.path.exists(os.path.join(BASEDIR, "scripts", "add", filename))

  def test_alert_text_length_tici(self, monkeypatch):
    # C4 wraps the final text in its renderer, covered by TestMiciAlertLayout.
    module = device_events("tici", monkeypatch)
    font_path = os.path.join(BASEDIR, "openpilot/selfdrive/assets/fonts")
    regular_font_path = os.path.join(font_path, "Inter-SemiBold.ttf")
    bold_font_path = os.path.join(font_path, "Inter-Bold.ttf")
    semibold_font_path = os.path.join(font_path, "Inter-SemiBold.ttf")

    max_text_width = 2160 - 300  # full screen width is usable, minus sidebar
    draw = ImageDraw.Draw(Image.new('RGB', (0, 0)))

    fonts = {
      AlertSize.small: [ImageFont.truetype(semibold_font_path, 74)],
      AlertSize.mid: [ImageFont.truetype(bold_font_path, 88),
                      ImageFont.truetype(regular_font_path, 66)],
    }

    for alert in (a for kinds in module.EVENTS.values() for a in kinds.values()):
      if not isinstance(alert, module.Alert):
        alert = alert(self.CP, self.CS, self.sm, metric=False, soft_disable_time=100, personality=log.LongitudinalPersonality.standard)

      # for full size alerts, both text fields wrap the text,
      # so it's unlikely that they  would go past the max width
      if alert.alert_size in (AlertSize.none, AlertSize.full):
        continue

      for i, txt in enumerate([alert.alert_text_1, alert.alert_text_2]):
        if i >= len(fonts[alert.alert_size]):
          break

        font = fonts[alert.alert_size][i]
        left, _, right, _ = draw.textbbox((0, 0), txt, font)
        width = right - left
        msg = f"type: {alert.alert_type} msg: {txt}"
        assert width <= max_text_width, msg

  def test_alert_sanity_check(self):
    for event_types in EVENTS.values():
      for event_type, a in event_types.items():
        # TODO: add callback alerts
        if not isinstance(a, Alert):
          continue

        if a.alert_size == AlertSize.none:
          assert len(a.alert_text_1) == 0
          assert len(a.alert_text_2) == 0
        elif a.alert_size == AlertSize.small:
          assert len(a.alert_text_1) > 0
          assert len(a.alert_text_2) == 0
        elif a.alert_size == AlertSize.mid:
          assert len(a.alert_text_1) > 0
          assert len(a.alert_text_2) > 0
        else:
          assert len(a.alert_text_1) > 0

        assert a.duration >= 0.

        if event_type not in (ET.WARNING, ET.PERMANENT, ET.PRE_ENABLE):
          assert a.creation_delay == 0.

  def test_offroad_alerts(self):
    params = Params()
    for a in self.offroad_alerts:
      # set the alert
      alert = copy.copy(self.offroad_alerts[a])
      set_offroad_alert(a, True)
      alert['extra'] = ''
      assert alert == params.get(a)

      # then delete it
      set_offroad_alert(a, False)
      assert params.get(a) is None

  def test_offroad_alerts_extra_text(self):
    params = Params()
    for i in range(50):
      # set the alert
      a = random.choice(list(self.offroad_alerts))
      alert = self.offroad_alerts[a]
      set_offroad_alert(a, True, extra_text="a"*i)

      written_alert = params.get(a)
      assert "a"*i == written_alert['extra']
      assert alert["text"] == written_alert['text']

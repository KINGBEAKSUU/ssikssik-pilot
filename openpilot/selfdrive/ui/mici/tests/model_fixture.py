import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.ui.tests.test_ssikssik_model_renderer_lane_visibility import model_renderer_module as model_renderer_module


def load_module(monkeypatch, name, path):
  spec = importlib.util.spec_from_file_location(name, path)
  module = importlib.util.module_from_spec(spec)
  monkeypatch.setitem(sys.modules, name, module)
  spec.loader.exec_module(module)
  return module


@pytest.fixture
def mici_model(model_renderer_module, monkeypatch):
  shared = model_renderer_module
  ui = sys.modules['openpilot.selfdrive.ui.ui_state']
  ui.UIStatus = SimpleNamespace(DISENGAGED=0, ENGAGED=1, OVERRIDE=2)
  application = sys.modules['openpilot.system.ui.lib.application']
  application.FontWeight.MEDIUM = 1
  monkeypatch.setitem(sys.modules, 'openpilot.system.ui.lib.multilang', SimpleNamespace(tr=lambda text: text))
  monkeypatch.setitem(sys.modules, 'openpilot.system.ui.lib.text_measure', SimpleNamespace(measure_text_cached=lambda *_args: shared.rl.Vector2(30, 13)))
  directory = Path(__file__).parents[1] / 'onroad'
  return load_module(monkeypatch, '_test_mici_vision_model', directory / 'model_renderer.py')

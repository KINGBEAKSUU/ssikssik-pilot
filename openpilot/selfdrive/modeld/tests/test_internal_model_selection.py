import ast
import hashlib
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from openpilot.common import big_model_catalog as catalog, internal_model_catalog as internal
from openpilot.selfdrive.modeld import cheddar_model as client, cheddar_runtime, internal_model


def test_internal_model_bytes_match_their_compiler_contracts():
  expected = {
    'driving_cd210.onnx': 'f73a9e535523d5e9acb9e642c64e33d631825dc8ba74123757d107cedd047bb5',
    'driving_supercombo.onnx': cheddar_runtime.CHEDDAR.model_sha256,
    'scarab.onnx': cheddar_runtime.SCARAB.model_sha256,
  }
  models_dir = Path(__file__).parents[1] / 'models'
  for filename, digest in expected.items():
    with (models_dir / filename).open('rb') as stream:
      assert hashlib.file_digest(stream, 'sha256').hexdigest() == digest


def test_runtime_archives_match_both_pinned_specs():
  runtimes_dir = Path(__file__).parents[1] / 'runtimes'
  for spec in (cheddar_runtime.CHEDDAR, cheddar_runtime.SCARAB):
    archive = runtimes_dir / f'tinygrad-{spec.revision}.tar.gz'
    with archive.open('rb') as stream:
      assert hashlib.file_digest(stream, 'sha256').hexdigest() == spec.archive_sha256


@pytest.mark.parametrize('kind,expected_name', [('cheddar', 'driving_tinygrad.pkl'), ('scarab', 'scarab_tinygrad.pkl'), ('k-model', 'k-model_tinygrad.pkl')])
def test_model_factory_selects_isolated_runtime_and_keeps_legacy_external(monkeypatch, kind, expected_name):
  # Exercise the production factory without loading vehicle-only native modules.
  path = Path(__file__).parents[1] / 'modeld.py'
  cls = next(node for node in ast.parse(path.read_text(encoding='utf8')).body
             if isinstance(node, ast.ClassDef) and node.name == 'ModelState')
  method = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == '__new__')
  minimal = ast.ClassDef(name='ModelState', bases=[], keywords=[], body=[method], decorator_list=[])
  scope = {}
  exec(compile(ast.fix_missing_locations(ast.Module(body=[minimal], type_ignores=[])), str(path), 'exec'), scope)
  monkeypatch.setattr(internal, 'effective_id', lambda: kind)
  calls = []
  monkeypatch.setattr(client, 'CheddarModelState', lambda *args: calls.append(args) or f'isolated-{kind}')
  assert scope['ModelState'](1928, 1208, False) == f'isolated-{kind}'
  assert calls == [(1928, 1208, internal.ROOT / expected_name, kind)]
  assert isinstance(scope['ModelState'].__new__(scope['ModelState'], 1928, 1208, True), scope['ModelState'])


def test_cd210_factory_keeps_legacy_runtime(monkeypatch):
  monkeypatch.setattr(internal, 'effective_id', lambda: 'cd210')
  path = Path(__file__).parents[1] / 'modeld.py'
  cls = next(n for n in ast.parse(path.read_text(encoding='utf8')).body if isinstance(n, ast.ClassDef) and n.name == 'ModelState')
  method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == '__new__')
  minimal = ast.ClassDef(name='ModelState', bases=[], keywords=[], body=[method], decorator_list=[])
  scope = {}
  exec(compile(ast.fix_missing_locations(ast.Module(body=[minimal], type_ignores=[])), str(path), 'exec'), scope)
  assert isinstance(scope['ModelState'].__new__(scope['ModelState'], 1344, 760, False), scope['ModelState'])


def test_internal_selection_is_independent_and_frozen(monkeypatch, tmp_path):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(catalog, 'boot_id', lambda: 'first')
  catalog.freeze_boot()
  catalog.select_internal('scarab')
  catalog.select('springbock')
  assert catalog.freeze_boot() == 'n16'
  assert catalog.internal_id() == 'cd210'
  monkeypatch.setattr(catalog, 'boot_id', lambda: 'second')
  assert catalog.freeze_boot() == 'springbock'
  assert catalog.internal_id() == 'scarab'
  catalog.select('light-speed-2')
  assert catalog.internal_id(pending=True) == 'scarab'
  with pytest.raises(ValueError):
    catalog.select_internal('../model')
  monkeypatch.setattr(client, 'CheddarModelState', lambda w, h, path, kind: (w, h, path, kind))
  assert internal_model.load(1344, 760, None, enable_shadow=True) == (1344, 760, internal_model.artifact_for('scarab'), 'scarab')
  catalog.select_internal('cheddar')
  assert catalog.internal_id() == 'scarab'
  assert catalog.internal_id(pending=True) == 'cheddar'
  assert catalog.preferences()['selected'] == 'light-speed-2'
  monkeypatch.setattr(catalog, 'boot_id', lambda: 'third')
  assert catalog.freeze_boot() == 'light-speed-2'
  assert catalog.internal_id() == 'cheddar'
  assert internal_model.load(1344, 760, None, enable_shadow=True) == (1344, 760, internal.pkl_path('cheddar'), 'cheddar')


@pytest.mark.parametrize('key', ['scarab', 'k-model'])
def test_bad_artifact_uses_cd210_for_rest_of_boot(monkeypatch, tmp_path, key):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  catalog.select('springbock')
  catalog.select_internal(key)
  catalog.freeze_boot()
  monkeypatch.setattr(internal_model, 'artifact_for', lambda model: tmp_path / f'{model}.pkl')
  stamp = internal_model.artifact_for(key).with_suffix('.stamp')
  stamp.touch()

  def broken(*args, **kwargs):
    raise ValueError('bad checkpoint')
  monkeypatch.setattr(client, 'CheddarModelState', broken)
  assert internal_model.load(1928, 1208, lambda *args, **kw: (args, kw), enable_shadow=False) == (
    (1928, 1208, False), {'enable_shadow': False})
  assert catalog.freeze_boot() == 'springbock'
  assert not stamp.exists()
  assert catalog.internal_id() == 'cd210'
  assert catalog.internal_id(pending=True) == key
  assert internal.failed() is True


def test_k_model_internal_only(monkeypatch, tmp_path):
  from openpilot.selfdrive.modeld import model_library
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(catalog, 'boot_id', lambda: 'first')
  catalog.freeze_boot()
  catalog.select_internal('k-model')
  assert catalog.internal_id() == 'cd210'
  assert model_library.status()['internal_noo'] == ['k-model']
  monkeypatch.setattr(catalog, 'boot_id', lambda: 'second')
  assert catalog.freeze_boot() == 'n16'
  monkeypatch.setattr(client, 'CheddarModelState', lambda w, h, path, model: (path.name, model))
  assert internal_model.load(1928, 1208, None, enable_shadow=False) == ('k-model_tinygrad.pkl', 'k-model')
  assert 'k-model' not in catalog.available()
  with (internal_model.ROOT / 'models/k-model.onnx').open('rb') as stream:
    assert hashlib.file_digest(stream, 'sha256').hexdigest() == cheddar_runtime.K_SHA256


def test_prepare_caches_only_the_selected_artifact(tmp_path, monkeypatch):
  from openpilot.selfdrive.modeld import helpers
  builds = []
  monkeypatch.setattr(internal_model, 'artifact_for', lambda model: tmp_path / f'{model}.pkl')
  monkeypatch.setattr(helpers, 'get_tg_input_devices', lambda *args: {'WARP_DEV': 'QCOM'})
  monkeypatch.setattr(cheddar_runtime, 'ensure_runtime', lambda directory, spec: None)

  def compile_model(args, **kwargs):
    key = args[args.index('--kind') + 1]
    assert Path(args[args.index('--onnx') + 1]).name == f'{key}.onnx'
    assert kwargs['env']['DEV'] == 'QCOM'
    Path(args[args.index('--output') + 1]).write_bytes(key.encode())
    builds.append(key)

  monkeypatch.setattr(internal_model.subprocess, 'run', compile_model)
  for selected in ('cd210', 'k-model', 'k-model', 'scarab', 'k-model'):
    monkeypatch.setattr(internal, 'effective_id', lambda key=selected: key)
    internal_model.prepare()
  assert builds == ['k-model', 'scarab']
  assert (tmp_path / 'k-model.pkl').read_bytes() == b'k-model'


def test_warm_parent_qcom_uses_cd210_oob_pickle_and_handles_missing_file(monkeypatch, tmp_path):
  from openpilot.selfdrive.modeld.jetlink import model as jetlink_model

  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  catalog.select_internal('scarab')
  catalog.freeze_boot()
  assert internal.effective_id() == 'scarab'
  assert client.CheddarModelState.isolated_runtime is True

  flushed = []
  opened = []
  warp_calls = []

  class FakeDevice:
    def __getitem__(self, key):
      assert key == 'QCOM'
      return SimpleNamespace(device='QCOM')

  class FakeTensor:
    def __init__(self, data, device=None):
      self.data, self.device = data, device
    def realize(self):
      return self

  class FakeStream:
    def __enter__(self):
      return self
    def __exit__(self, *exc):
      return False

  def fake_warp(**kwargs):
    warp_calls.append(kwargs)
    return SimpleNamespace(numpy=lambda: None)

  monkeypatch.setitem(sys.modules, 'tinygrad', SimpleNamespace(Device=FakeDevice(), Tensor=FakeTensor))
  monkeypatch.setitem(sys.modules, 'tinygrad.runtime.ops_qcom', SimpleNamespace(dcache_flush=lambda: flushed.append(True)))
  monkeypatch.setitem(sys.modules, 'openpilot.common.file_chunker',
                      SimpleNamespace(open_file_chunked=lambda p: opened.append(p) or FakeStream()))
  monkeypatch.setitem(sys.modules, 'openpilot.selfdrive.modeld.helpers',
                      SimpleNamespace(load_oob=lambda s: {(1344, 760): fake_warp}))

  jetlink_model.warm_parent_qcom(1344, 760, {'tfm': 't', 'big_tfm': 'bt'})
  assert flushed == [True]
  assert opened == [internal.pkl_path('cd210')]
  assert len(warp_calls) == 1 and set(warp_calls[0]) == {'tfm', 'big_tfm', 'frame', 'big_frame'}

  def missing(_path):
    raise FileNotFoundError('not built yet')

  monkeypatch.setitem(sys.modules, 'openpilot.common.file_chunker', SimpleNamespace(open_file_chunked=missing))
  jetlink_model.warm_parent_qcom(1344, 760, {'tfm': 't', 'big_tfm': 'bt'})
  assert len(flushed) == 2 and len(warp_calls) == 1

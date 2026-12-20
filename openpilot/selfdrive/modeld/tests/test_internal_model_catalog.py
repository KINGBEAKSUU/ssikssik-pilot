import hashlib

import pytest
from openpilot.common import big_model_catalog as C, internal_model_catalog as I
from openpilot.selfdrive.modeld import model_library


@pytest.fixture
def store(tmp_path, monkeypatch):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(C, 'boot_id', lambda: 'boot-one')
  return tmp_path


def test_choice_is_independent_and_frozen_until_next_real_boot(store, monkeypatch):
  C.freeze_boot()
  assert I.freeze_boot() == 'cd210'
  I.select('cheddar')
  C.select('flip-flop')
  assert I.freeze_boot() == I.effective_id() == 'cd210'
  assert C.effective_id() == 'n16'
  assert model_library.status()['internal_selection']['reboot_required']
  monkeypatch.setattr(C, 'boot_id', lambda: 'boot-two')
  assert I.freeze_boot() == 'cheddar'
  assert C.freeze_boot() == 'flip-flop'
  assert I.pkl_path().name == 'driving_tinygrad.pkl'
  assert I.onnx_path().name == 'driving_supercombo.onnx'
  assert not model_library.status()['reboot_required']
  I.select('cd210')
  assert I.effective_id() == 'cheddar'  # worker recovery must keep the boot choice


@pytest.mark.parametrize('value', ['unknown', '../cd210', '', None, [], {}])
def test_invalid_choices_do_not_replace_preference(store, value):
  I.select('cheddar')
  with pytest.raises(ValueError): I.select(value)
  assert I.selected() == 'cheddar'


@pytest.mark.parametrize('value', ['{bad', '{"selected": []}', '{"selected": "unknown"}'])
def test_corrupt_preference_or_boot_falls_back_to_cd210(store, value):
  (store / 'internal-selection.json').write_text(value)
  (store / 'internal-boot-selection.json').write_text(value)
  assert I.selected() == I.effective_id() == I.freeze_boot() == 'cd210'


def test_cd210_restores_exact_pre_cheddar_bytes():
  source = I.ROOT / 'driving_cd210.onnx'
  with source.open('rb') as stream:
    assert hashlib.file_digest(stream, 'sha256').hexdigest() == 'f73a9e535523d5e9acb9e642c64e33d631825dc8ba74123757d107cedd047bb5'


def test_launcher_cli_freezes_internal_and_external_together(store):
  import os
  import subprocess
  import sys
  I.select('cd210')
  result = subprocess.run([sys.executable, '-m', 'openpilot.common.big_model_catalog'],
                          cwd=C.ROOT, env=os.environ.copy(), text=True, capture_output=True, check=True)
  assert result.stdout.strip() == 'n16'
  assert C.read_json(store / 'internal-boot-selection.json')['selected'] == 'cd210'
  assert C.read_json(store / 'boot-selection.json')['selected'] == 'n16'


def test_unified_four_model_catalog_and_failure_status(store, monkeypatch):
  assert C.INTERNAL == I.MODELS == {'cd210': 'CD210', 'cheddar': 'Cheddar', 'scarab': 'Scarab', 'k-model': 'K-model Nav'}
  I.select('scarab')
  monkeypatch.setattr(C, 'boot_id', lambda: 'boot-scarab')
  assert I.freeze_boot() == 'scarab'
  assert I.onnx_path().name == 'scarab.onnx'
  assert I.pkl_path().name == 'scarab_tinygrad.pkl'
  status = model_library.status()
  assert [m['id'] for m in status['internal_selection']['models']] == ['cd210', 'cheddar', 'scarab', 'k-model']
  assert status['internal'] == 'Scarab'
  assert status['internal_failed'] is False
  I.mark_failed('scarab')
  status = model_library.status()
  assert I.effective_id() == 'cd210'
  assert I.selected() == 'scarab'
  assert status['internal'] == 'CD210'
  assert status['internal_failed'] is True
  assert status['internal_selection']['failed'] is True

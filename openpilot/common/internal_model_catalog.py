"""Internal policy preference, frozen before build and inference for one boot."""
from pathlib import Path
from openpilot.common import big_model_catalog as C

DEFAULT = 'cd210'  # the previous fixed internal model; Cheddar, Scarab and K-model Nav stay selectable
MODELS = {'cd210': 'CD210', 'cheddar': 'Cheddar', 'scarab': 'Scarab', 'k-model': 'K-model Nav'}
ISOLATED_MODELS = ('cheddar', 'scarab', 'k-model')
ROOT = Path(__file__).resolve().parents[1] / 'selfdrive/modeld/models'
ONNX_FILES = {'cd210': 'driving_cd210.onnx', 'cheddar': 'driving_supercombo.onnx', 'scarab': 'scarab.onnx', 'k-model': 'k-model.onnx'}
PKL_FILES = {'cd210': 'driving_cd210_tinygrad.pkl', 'cheddar': 'driving_tinygrad.pkl', 'scarab': 'scarab_tinygrad.pkl', 'k-model': 'k-model_tinygrad.pkl'}


def selected():
  key = C.read_json(C.storage() / 'internal-selection.json').get('selected')
  return key if isinstance(key, str) and key in MODELS else DEFAULT


def effective_id():
  value = C.read_json(C.storage() / 'internal-boot-selection.json')
  key = value.get('selected')
  return key if value.get('boot') == C.boot_id() and isinstance(key, str) and key in MODELS else DEFAULT


def failed():
  value = C.read_json(C.storage() / 'internal-boot-selection.json')
  return value.get('boot') == C.boot_id() and value.get('failed') is True


@C.synchronized
def freeze_boot():
  path = C.storage() / 'internal-boot-selection.json'
  value = C.read_json(path)
  if value.get('boot') != C.boot_id() or not isinstance(value.get('selected'), str) or value['selected'] not in MODELS:
    C.atomic_json(path, {'boot': C.boot_id(), 'selected': selected()})
  return effective_id()


@C.synchronized
def select(key):
  if not isinstance(key, str) or key not in MODELS:
    raise ValueError('unknown internal model')
  C.atomic_json(C.storage() / 'internal-selection.json', {'selected': key})


@C.synchronized
def mark_failed(key=None):
  # Never retry a failed isolated worker on every modeld restart during this boot.
  path = C.storage() / 'internal-boot-selection.json'
  value = C.read_json(path)
  current = value.get('selected')
  if value.get('boot') == C.boot_id() and current in ISOLATED_MODELS and (key is None or current == key):
    C.atomic_json(path, {**value, 'selected': DEFAULT, 'failed': True, 'failed_model': current})


def onnx_path(key=None):
  return ROOT / ONNX_FILES[effective_id() if key is None else key]


def pkl_path(key=None):
  return ROOT / PKL_FILES[effective_id() if key is None else key]


def status():
  current, pending = effective_id(), selected()
  return {'models': [{'id': key, 'name': name} for key, name in MODELS.items()],
          'effective': current, 'selected': pending, 'reboot_required': current != pending,
          'failed': failed()}

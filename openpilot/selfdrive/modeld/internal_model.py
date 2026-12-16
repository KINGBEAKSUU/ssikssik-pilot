"""Prepare optional Scarab once at startup and dispatch isolated internal models.

CD210 stays available independently as the fallback and QCOM warp-priming artifact.
"""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback

from openpilot.common import internal_model_catalog as internal
from openpilot.selfdrive.modeld import cheddar_runtime as runtime

ROOT = Path(__file__).resolve().parent
ARTIFACT = ROOT / 'models/scarab_tinygrad.pkl'


def prepare():
  if internal.effective_id() != 'scarab':
    return
  from openpilot.selfdrive.modeld.helpers import get_tg_input_devices
  device = get_tg_input_devices('openpilot.selfdrive.modeld.modeld', False)['WARP_DEV']
  if device == 'CPU' and sys.platform != 'darwin':
    device = 'CPU:LLVM'
  identity = hashlib.sha256(device.encode())
  for source in (Path(__file__), Path(runtime.__file__), ROOT / 'precompiled_artifact.py',
                 ROOT.parents[1] / 'system/camerad/cameras/nv12_info.py'):
    identity.update(source.read_bytes())
  runtime.ensure_runtime(ARTIFACT.parent / '.cheddar-runtime', runtime.SCARAB)
  marker = ARTIFACT.with_suffix('.stamp')
  if ARTIFACT.is_file() and marker.is_file() and marker.read_text() == identity.hexdigest():
    return
  env = os.environ | {'DEV': device, 'OPENBLAS_NUM_THREADS': '1', 'OMP_NUM_THREADS': '1'}
  if device == 'QCOM':
    env.update(IMAGE='1', FLOAT16='1', NOLOCALS='1', JIT_BATCH_SIZE='0', OPENPILOT_HACKS='1')
  with tempfile.TemporaryDirectory(dir=ARTIFACT.parent, prefix='.scarab-') as directory:
    output = Path(directory) / ARTIFACT.name
    subprocess.run([sys.executable, runtime.__file__, '--kind', 'scarab', '--onnx', str(ROOT / 'models/scarab.onnx'),
                    '--output', str(output), '--camera-resolutions', '1928x1208', '1344x760'],
                   env=env, check=True, timeout=600)
    output.replace(ARTIFACT)
    marker.write_text(identity.hexdigest())


def load_isolated(width, height, pkl_path=None):
  kind = internal.effective_id()
  if kind not in internal.ISOLATED_MODELS:
    return None
  try:
    from openpilot.selfdrive.modeld.cheddar_model import CheddarModelState
    artifact = pkl_path or (ARTIFACT if kind == 'scarab' else internal.pkl_path(kind))
    return CheddarModelState(width, height, artifact, kind)
  except Exception:
    if pkl_path is not None:
      raise
    traceback.print_exc()
    internal.mark_failed(kind)
    if kind == 'scarab':
      try:
        ARTIFACT.with_suffix('.stamp').unlink(missing_ok=True)
      except OSError:
        traceback.print_exc()
    return None


def load(width, height, default, *, enable_shadow=True):
  isolated = load_isolated(width, height)
  if isolated is not None:
    return isolated
  return default(width, height, False, enable_shadow=enable_shadow)


if __name__ == '__main__':
  try:
    prepare()
  except Exception:
    traceback.print_exc()
    internal.mark_failed('scarab')

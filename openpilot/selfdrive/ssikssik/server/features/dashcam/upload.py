import math
import os
import subprocess
import unicodedata
from typing import Any

from openpilot.system.hardware import HARDWARE

from ...services.dashcam_upload_report import (
  upload_message_lines as upload_message_lines,
  upload_share_text as upload_share_text,
)
from ...services.params import HAS_PARAMS, Params


def param_text(params: Any, key: str, default: str = "unknown") -> str:
  try:
    if not params:
      return default
    value = params.get(key)
    if isinstance(value, bytes):
      value = value.decode("utf-8", errors="replace")
    value = str(value or "").strip()
    return value or default
  except Exception:
    return default


def repo_dir() -> str:
  return os.environ.get("CARROT_REPO_DIR", "/data/openpilot")


def git_text(args: list[str], default: str = "") -> str:
  try:
    result = subprocess.run(
      ["git", *args],
      cwd=repo_dir(),
      capture_output=True,
      text=True,
      timeout=4,
    )
    if result.returncode == 0:
      value = (result.stdout or "").strip()
      return value or default
  except Exception:
    pass
  return default


def device_serial(params: Any) -> str:
  for key in ("HardwareSerial", "DeviceSerial", "Serial", "CarrotSerial"):
    value = param_text(params, key, "")
    if value:
      return value
  for env_key in ("CARROT_DEVICE_SERIAL", "DEVICE_SERIAL", "SERIAL"):
    value = os.environ.get(env_key, "").strip()
    if value:
      return value
  try:
    getter = getattr(HARDWARE, "get_serial", None)
    if callable(getter):
      value = str(getter() or "").strip()
      if value:
        return value
  except Exception:
    pass
  return "unknown"


def upload_metadata(params: Any) -> dict[str, str]:
  return {
    "carName": param_text(params, "CarName", "none"),
    "dongleId": param_text(params, "DongleId", "unknown"),
    "serial": device_serial(params),
    "branch": git_text(["branch", "--show-current"], "unknown"),
    "commit": git_text(["rev-parse", "--short", "HEAD"], "unknown"),
    "commitDate": git_text(["show", "-s", "--date=format:%Y-%m-%d %H:%M:%S", "--format=%cd", "HEAD"], "unknown"),
  }


def current_upload_metadata() -> dict[str, str]:
  return upload_metadata(Params() if HAS_PARAMS else None)


UPLOAD_REASON_TAGS = ("steer", "brake", "accel", "disengage", "navdy", "screen", "other")
UPLOAD_REASON_TEXT_MAX = 300
# Control, format (bidi marks such as U+061C and U+202E, zero-width) and surrogate characters, and line/paragraph
# separators: none belongs in one line of a note (Codex review 2026-12-04).
_REASON_UNPRINTABLE_CATEGORIES = frozenset(("Cc", "Cf", "Cs", "Zl", "Zp"))


def _reason_line(text: str) -> str:
  text = "".join(" " if unicodedata.category(ch) in _REASON_UNPRINTABLE_CATEGORIES else ch for ch in text[:4000])
  return " ".join(text.split())[:UPLOAD_REASON_TEXT_MAX]


def _finite(value: Any) -> float | None:
  if isinstance(value, bool) or not isinstance(value, (int, float)):
    return None
  try:
    number = float(value)
  except OverflowError:   # a JSON integer beyond a float
    return None
  return number if math.isfinite(number) else None


def upload_reason_meta(reason: Any, segments: list[str]) -> dict[str, str]:
  """The uploader's note from the Upload Logs dialog as metadata for the NAS manifest.

  reason: {"tags": [ids], "text": one line, "at": {"segment": one of segments, "offset": s, "epoch": unix s}}.
  A wrong type anywhere is the caller's error (ValueError, a 400); unknown tags, a moment outside the chosen
  segments and numbers out of range are dropped. A missing or null epoch means the time is not known."""
  if reason is None:
    return {}
  if not isinstance(reason, dict):
    raise ValueError("reason must be an object")
  meta: dict[str, str] = {}
  tags = reason.get("tags", [])
  if not isinstance(tags, list) or len(tags) > 20 or not all(isinstance(tag, str) for tag in tags):
    raise ValueError("reason.tags must be a list of up to 20 strings")
  picked = [tag for tag in dict.fromkeys(tags) if tag in UPLOAD_REASON_TAGS]
  if picked:
    meta["reasonTags"] = ",".join(picked)
  text = reason.get("text", "")
  if not isinstance(text, str):
    raise ValueError("reason.text must be a string")
  text = _reason_line(text)
  if text:
    meta["reason"] = text
  at = reason.get("at")
  if at is not None:
    if not isinstance(at, dict):
      raise ValueError("reason.at must be an object")
    segment, offset, epoch = at.get("segment"), at.get("offset"), at.get("epoch")
    if not isinstance(segment, str):
      raise ValueError("reason.at.segment must be a string")
    if _finite(offset) is None or (epoch is not None and _finite(epoch) is None):
      raise ValueError("reason.at.offset and reason.at.epoch must be finite numbers")
    offset = _finite(offset)
    if segment in segments and 0 <= offset <= 3600:
      meta["reasonSegment"] = segment
      meta["reasonOffset"] = str(int(offset))
      epoch = _finite(epoch) if epoch is not None else None
      if epoch is not None and 1_500_000_000 <= epoch <= 4_102_444_800:
        meta["reasonEpoch"] = str(int(epoch))
  return meta

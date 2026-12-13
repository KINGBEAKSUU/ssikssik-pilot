from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from openpilot.selfdrive.ssikssik.web_upload import DEFAULT_WEB_UPLOAD_URL


SHARE_URL = re.compile(re.escape(DEFAULT_WEB_UPLOAD_URL) + r"/s/[A-Za-z0-9_-]{43}")


def upload_message_lines(payload: dict[str, Any], max_results: int | None = None) -> list[str]:
  meta = payload.get("meta") or {}
  commit = str(meta.get("commit") or "").strip()
  commit_date = meta.get("commitDate") or "unknown"
  commit_text = (
    f"[{commit}](https://github.com/ssikssik/ssikssik-pilot/commit/{commit})"
    if re.fullmatch(r"[0-9a-fA-F]{7,40}", commit)
    else "unknown"
  )
  uploaded = [item for item in payload.get("results") or [] if item.get("ok")]
  failed = [item for item in payload.get("results") or [] if not item.get("ok")]
  result_items = uploaded + failed
  visible_items = result_items if max_results is None else result_items[:max_results]
  note = str(payload.get("note") or "").strip()
  lines = [note, ""] if note else []
  labels = {"steer": "조향", "brake": "감속·제동", "accel": "가속", "disengage": "해제·경고", "navdy": "나브디", "screen": "화면", "other": "기타"}
  tags = [labels[tag] for tag in meta.get("reasonTags", "").split(",") if tag in labels]
  if tags:
    lines.insert(0, " · ".join(tags))
  if meta.get("reasonSegment"):
    minute, second = divmod(int(meta["reasonOffset"]), 60)
    moment = f'{meta["reasonSegment"]} +{minute}:{second:02d}'
    if meta.get("reasonEpoch"):
      clock = datetime.fromtimestamp(int(meta["reasonEpoch"]), timezone(timedelta(hours=9)))
      moment += f" ({clock:%Y-%m-%d %H:%M:%S} KST)"
    lines += [f"문제 시각 {moment}", ""]
  if lines and lines[-1]:
    lines.append("")
  lines += [
    "# ssikssik pilot Dashcam Upload",
    "### Upload",
    f"- Time: {payload.get('uploadedAt') or ''}",
    f"- Path: `{payload.get('remoteBasePath') or 'logs/routes/'}`",
  ]
  if payload.get("shareExpiresAt"):
    lines.append(f"- Expires: {payload['shareExpiresAt']} (7일)")
  lines += [
    "### Device",
    f"- Car name: {meta.get('carName') or 'none'}",
    f"- DongleId: {meta.get('dongleId') or 'unknown'}",
    f"- Serial: {meta.get('serial') or 'unknown'}",
    f"- Branch: {meta.get('branch') or 'unknown'}",
    f"- Commit: {commit_text} ({commit_date})",
  ]

  lines.append("### Result")
  for item in visible_items:
    segment = str(item.get("segment") or "unknown")
    if item.get("ok"):
      url = str(item.get("shareUrl") or "")
      if SHARE_URL.fullmatch(url):
        lines.append(f"- [{segment} OK · Open]({url})")
      else:
        suffix = " · 공유 링크 미발급" if payload.get("share") else ""
        lines.append(f"- {segment} OK{suffix}")
    else:
      error = str(item.get("error") or "").strip()
      suffix = f": {error}" if error else ""
      lines.append(f"- {segment} FAILED{suffix}")

  hidden_count = len(result_items) - len(visible_items)
  if hidden_count > 0:
    lines.append(f"- ... +{hidden_count} more")
  if not result_items:
    lines.append("- none")
  return lines


def upload_share_text(payload: dict[str, Any]) -> str:
  return "\n".join(upload_message_lines(payload)).strip()


def discord_content(payload: dict[str, Any]) -> str:
  content = "\n".join(upload_message_lines(payload, max_results=24)).strip()
  if len(content) <= 1900:
    return content

  content = "\n".join(upload_message_lines(payload, max_results=10)).strip()
  if len(content) <= 1900:
    return content

  return "\n".join(upload_message_lines(payload, max_results=3)).strip()[:1900]

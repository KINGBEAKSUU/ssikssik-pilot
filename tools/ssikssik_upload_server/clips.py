"""Private staging and scoped playback for WIP-FR dashcam clips."""
from __future__ import annotations

import asyncio
import gzip
import hmac
import io
import json
import logging
import math
import re
import secrets
import shutil
import string
import zlib
from datetime import UTC, datetime
from pathlib import Path

from aiohttp import web

MIB = 1024 ** 2
ORIGIN = "https://logs.ssikssik.synology.me/clip"
FPS = 20
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
VIEWER = None  # The standalone DSM package embeds clip_viewer.html here.


def now() -> int:
  return int(datetime.now(UTC).timestamp())


def frames(sources):
  return sum(s["last"] - s["first"] + 1 for s in sources)


def valid_source(s):
  return (isinstance(s, dict) and all(type(s.get(k)) is int for k in ("first", "last", "total"))
          and 0 <= s["first"] <= s["last"] < s["total"] <= 3600)


def bundle(raw: bytes, count: int, title: str, note: str) -> bytes:
  """Allow only frame-aligned numeric series and overlay geometry into the public viewer."""
  try:
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
      data = stream.read(8 * MIB + 1)
    if len(data) > 8 * MIB:
      raise ValueError
    obj = json.loads(data)
    if obj["v"] != 1 or obj["fps"] != FPS or obj["frames"] != count:
      raise ValueError

    def number(x):
      return type(x) in (int, float) and math.isfinite(x) and abs(x) < 1e7

    def vector(values, limit=128):
      if not isinstance(values, list) or len(values) > limit or not all(number(v) for v in values):
        raise ValueError
      return values

    series = {}
    for name in ("v", "angle", "angleModel", "anglePlan", "torqueDriver", "torqueCmd", "a", "flags", "decel", "decelKph"):
      values = obj["series"].get(name)
      if values is None and name not in ("v", "angle"):
        continue
      if not isinstance(values, list) or len(values) != count or any(x is not None and not number(x) for x in values):
        raise ValueError
      series[name] = values
    camera = obj["meta"]["camera"]
    calibration = obj["meta"]["calib"]
    intrinsics = vector([camera[k] for k in ("width", "height", "focal")] + [calibration["height"]])
    rpy = vector(calibration["rpy"], 3)
    model = obj["model"]["frames"]
    if min(intrinsics) <= 0 or len(rpy) != 3 or not isinstance(model, list) or len(model) != count:
      raise ValueError
    paths = []
    for frame in model:
      if frame is None:
        paths.append(None)
        continue
      x, y, z = frame["p"]
      paths.append([vector(x), vector(y), vector(z)])
    return json.dumps({"title": title, "note": note, "fps": FPS, "frames": count, "series": series,
                           "camera": intrinsics, "rpy": rpy, "paths": paths}, ensure_ascii=False, allow_nan=False).encode()
  except (ValueError, TypeError, AttributeError, KeyError, RecursionError, OverflowError, EOFError, OSError, zlib.error) as exc:
    raise web.HTTPBadRequest(text="invalid driving data") from exc


def ffmpeg_binary():
  try:
    from imageio_ffmpeg import get_ffmpeg_exe
  except ImportError:
    return "ffmpeg"
  return get_ffmpeg_exe()


async def render(work: Path, target: Path, sources: list, video: str):
  # Decode only the expected container. All file names and filters are generated locally.
  args = [ffmpeg_binary(), "-nostdin", "-hide_banner", "-loglevel", "error", "-xerror", "-filter_complex_threads", "1"]
  filters, labels = [], []
  for i, s in enumerate(sources):
    args += ["-protocol_whitelist", "file", "-threads", "2", "-max_pixels", "4200000", "-f",
             "hevc" if video == "hevc" else "mpegts", "-i", str(work / str(i))]
    # Count all decoded frames separately so a dropped frame cannot silently shift the overlays.
    filters.append(f"[{i}:v:0]split=2[v{i}][all{i}]")
    filters.append(f"[all{i}]scale=2:2,settb=1/20,setpts=N[count{i}]")
    filters.append(f"[v{i}]trim=start_frame={s['first']}:end_frame={s['last'] + 1},settb=1/20,setpts=N[cut{i}]")
    labels.append(f"[cut{i}]")
  filters.append("".join(labels) + f"concat=n={len(labels)}:v=1:a=0,settb=1/20,setpts=N[out]")
  args += ["-filter_complex", ";".join(filters), "-map", "[out]", "-map_metadata", "-1", "-an",
           "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
           "-r", "20", "-fps_mode", "cfr", "-movflags", "+faststart", "-f", "mp4", str(target)]
  for i in range(len(sources)):
    args += ["-map", f"[count{i}]"]
  args += ["-c:v", "rawvideo", "-threads", "1", "-fps_mode", "passthrough", "-f", "framecrc", "pipe:1"]
  proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
  counts = [0] * len(sources)
  try:
    async with asyncio.timeout(300):
      async for line in proc.stdout:
        if not line.startswith(b"#"):
          i = int(line.split(b",", 1)[0])
          counts[i] += 1
          if counts[i] > sources[i]["total"]:
            raise ValueError("unexpected extra frames")
      code = await proc.wait()
      expected = [s["total"] for s in sources]
      if code or counts != expected:
        raise ValueError(f"clip frame mismatch or encoding failure (FFmpeg exit={code}, decoded={counts}, expected={expected})")
  finally:
    if proc.returncode is None:
      proc.kill()
      # Drain the frame counter as well when validation or cancellation interrupts a read.
      await proc.communicate()


class ClipService:
  def __init__(self, uploads, ttl):
    self.uploads = uploads
    self.ttl = ttl
    self.work = uploads.config.db_path.parent / "clip-work"
    self.work.mkdir(exist_ok=True)
    self.output = uploads.config.storage_root / "clips"
    self.busy = set()
    self.tasks = {}
    self.worker = asyncio.Semaphore(1)
    self.unpack = asyncio.Semaphore(1)
    with uploads._connect() as db:
      db.execute("""CREATE TABLE IF NOT EXISTS clips (
        id TEXT PRIMARY KEY, upload_hash TEXT, delete_hash TEXT, view_hash TEXT UNIQUE,
        device TEXT, ip TEXT, spec TEXT, state TEXT, deadline INTEGER, expires INTEGER)""")
      db.execute("UPDATE clips SET state='failed' WHERE state='processing'")

  def register(self, app):
    prefix = "/clip/api/v1/clips"
    app.router.add_post(prefix, self.create)
    base = prefix + "/{id:[a-zA-Z0-9]{10}}"
    app.router.add_put(base + "/data", self.put)
    app.router.add_put(base + "/source/{index:[0-2]}", self.put)
    app.router.add_post(base + "/finish", self.finish)
    app.router.add_get(base + "/status", self.status)
    app.router.add_post(base + "/delete", self.delete)
    app.router.add_get("/clip/v/{key}", self.view)
    app.router.add_get("/clip/v/{key}/{file:video.mp4|data.json}", self.view)
    app.on_cleanup.append(self.shutdown)

  async def shutdown(self, app):
    tasks = list(self.tasks.values())
    for task in tasks:
      task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)

  def cleanup(self):
    with self.uploads._connect() as db:
      rows = db.execute("SELECT id FROM clips WHERE state != 'ready' AND deadline<=?", (now(),)).fetchall()
      for row in rows:
        cid = row["id"]
        if cid not in self.busy and cid not in self.tasks:
          shutil.rmtree(self.work / cid, ignore_errors=True)
          db.execute("DELETE FROM clips WHERE id=?", (cid,))
      # Expiry revokes playback, while the File Station copy and owner's delete key remain.
      db.execute("UPDATE clips SET view_hash=NULL WHERE expires<=? AND view_hash IS NOT NULL", (now(),))

  async def create(self, request):
    service = self.uploads
    ip = service.source_ip(request)
    service._check_session_rate(ip)
    body = await service._json_body(request, 8192)
    if not isinstance(body, dict):
      raise web.HTTPBadRequest()
    device = service._validate_device(body.get("device"))
    sources = body.get("sources")
    if (body.get("video") not in ("ts", "hevc") or not isinstance(sources, list) or not 1 <= len(sources) <= 3
        or not all(valid_source(s) for s in sources) or not FPS <= frames(sources) <= FPS * 60):
      raise web.HTTPBadRequest(text="invalid clip range")
    if not service._has_disk_space(512 * MIB):
      raise web.HTTPInsufficientStorage()
    spec = {"video": body["video"], "sources": sources, "title": str(body.get("title") or "")[:80], "note": str(body.get("note") or "")[:200]}
    cid = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(10))
    token, delete, view = (secrets.token_urlsafe(32) for _ in range(3))
    expires = now() + self.ttl
    with service._connect() as db:
      db.execute("INSERT INTO clips VALUES(?,?,?,?,?,?,?,?,?,?)",
                 (cid, service._token_hash(token), service._token_hash(delete), service._token_hash(view),
                  device, ip, json.dumps(spec), "uploading", now() + service.config.session_ttl_seconds, expires))
    (self.work / cid).mkdir(mode=0o700)
    return web.json_response({"ok": True, "id": cid, "token": token, "deleteKey": delete, "url": f"{ORIGIN}/v/{view}", "expiresAt": expires})

  def lookup(self, request, *, deleting=False):
    with self.uploads._connect() as db:
      row = db.execute("SELECT * FROM clips WHERE id=?", (request.match_info["id"],)).fetchone()
    if not row:
      if deleting:
        return None
      raise web.HTTPNotFound()
    if deleting:
      key = request.headers.get("X-Delete-Key", "")
      expected = row["delete_hash"]
    else:
      auth = request.headers.get("Authorization", "")
      if not auth.startswith("Bearer ") or row["deadline"] <= now() or row["ip"] != self.uploads.source_ip(request):
        raise web.HTTPUnauthorized()
      key, expected = auth[7:], row["upload_hash"]
    if not hmac.compare_digest(expected, self.uploads._token_hash(key)):
      raise web.HTTPForbidden()
    return row

  async def put(self, request):
    row = self.lookup(request)
    cid, spec = row["id"], json.loads(row["spec"])
    if row["state"] != "uploading" or cid in self.busy:
      raise web.HTTPConflict()
    name = request.match_info.get("index", "data")
    if name != "data" and int(name) >= len(spec["sources"]):
      raise web.HTTPBadRequest()
    size = request.content_length
    limit = min(self.uploads.config.max_file_bytes, (5 if name == "data" else 150) * MIB)
    if not size or size > limit:
      raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=size or 0)
    if not self.uploads._has_disk_space(size):
      raise web.HTTPInsufficientStorage()
    device, ip = row["device"], row["ip"]
    folder = self.work / cid
    part = folder / "incoming.part"
    self.busy.add(cid)
    try:
      await self.uploads._enter_upload(device)
      try:
        day = await self.uploads._reserve(device, ip, size)
        written = 0
        try:
          with part.open("wb") as out:
            async for chunk in request.content.iter_chunked(MIB):
              written += len(chunk)
              if written > size:
                raise web.HTTPBadRequest()
              out.write(chunk)
          if written != size:
            raise web.HTTPBadRequest()
          if name == "data":
            async with self.unpack:
              data = await asyncio.to_thread(bundle, part.read_bytes(), frames(spec["sources"]), spec["title"], spec["note"])
              part.write_bytes(data)
          part.replace(folder / name)
        finally:
          await self.uploads._finish_reservation(device, ip, day, size, written)
      finally:
        await self.uploads._leave_upload(device)
    finally:
      self.busy.discard(cid)
      part.unlink(missing_ok=True)
    return web.json_response({"ok": True})

  async def finish(self, request):
    row = self.lookup(request)
    cid, spec = row["id"], json.loads(row["spec"])
    if cid in self.busy or row["state"] != "uploading":
      raise web.HTTPConflict()
    if len(self.tasks) >= 6:
      raise web.HTTPTooManyRequests()
    folder = self.work / cid
    if not all((folder / name).is_file() for name in ["data", *map(str, range(len(spec["sources"])))]):
      raise web.HTTPBadRequest(text="missing input")
    with self.uploads._connect() as db:
      db.execute("UPDATE clips SET state='processing' WHERE id=?", (cid,))
    self.tasks[cid] = asyncio.create_task(self.process(cid, spec))
    return web.json_response({"ok": True})

  async def process(self, cid, spec):
    folder = self.work / cid
    dest = self.output / cid
    state = "failed"
    created = False
    try:
      async with self.worker:
        if self.output.is_symlink():
          raise ValueError("unexpected clip symlink")
        dest.mkdir(parents=True, mode=0o700)
        created = True
        await render(folder, dest / "video.part", spec["sources"], spec["video"])
        shutil.copyfile(folder / "data", dest / "data.json")
        (dest / "video.part").replace(dest / "video.mp4")
        state = "ready"
    except Exception:
      logging.exception("clip rendering failed")
    finally:
      if created and state != "ready" and not self.output.is_symlink() and not dest.is_symlink():
        try:
          for name in ("video.part", "data.json"):
            (dest / name).unlink(missing_ok=True)
          dest.rmdir()
        except OSError:
          logging.warning("could not remove incomplete clip %s", cid)
      shutil.rmtree(folder, ignore_errors=True)
      with self.uploads._connect() as db:
        db.execute("UPDATE clips SET state=? WHERE id=?", (state, cid))
      self.tasks.pop(cid, None)

  async def status(self, request):
    return web.json_response({"ok": True, "state": self.lookup(request)["state"]})

  async def delete(self, request):
    row = self.lookup(request, deleting=True)
    if row is None:
      return web.json_response({"gone": True}, status=404)
    cid = row["id"]
    if cid in self.busy:
      raise web.HTTPConflict()
    task = self.tasks.get(cid)
    if task:
      task.cancel()
      await asyncio.gather(task, return_exceptions=True)
      self.tasks.pop(cid, None)
    with self.uploads._connect() as db:
      db.execute("UPDATE clips SET state='deleted', view_hash=NULL WHERE id=?", (cid,))
    shutil.rmtree(self.work / cid, ignore_errors=True)
    folder = self.output / cid
    if row["state"] == "ready" and not (self.output.is_symlink() or folder.is_symlink()):
      for name in ("video.mp4", "video.part", "data.json"):
        (folder / name).unlink(missing_ok=True)
      if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()
    with self.uploads._connect() as db:
      db.execute("DELETE FROM clips WHERE id=?", (cid,))
    return web.json_response({"deleted": cid})

  async def view(self, request):
    key = request.match_info["key"]
    if not TOKEN.fullmatch(key):
      raise web.HTTPNotFound()
    with self.uploads._connect() as db:
      row = db.execute("SELECT id, expires FROM clips WHERE state='ready' AND view_hash=? AND expires>?",
                       (self.uploads._token_hash(key), now())).fetchone()
    if not row:
      raise web.HTTPNotFound(text="만료되었거나 삭제된 영상입니다.")
    name = request.match_info.get("file")
    if name is None:
      html = VIEWER or Path(__file__).with_name("clip_viewer.html").read_text(encoding="utf8")
      return web.Response(text=html, content_type="text/html", headers={
        "Content-Security-Policy": ("default-src 'none'; media-src 'self'; connect-src 'self'; style-src 'unsafe-inline'; "
                                    + "script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"),
      })
    folder = self.output / row["id"]
    if name not in ("video.mp4", "data.json") or self.output.is_symlink() or folder.is_symlink() or (folder / name).is_symlink():
      raise web.HTTPNotFound()
    return web.FileResponse(folder / name, headers={"X-Clip-Expires": str(row["expires"])})

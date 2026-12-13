import asyncio
import gzip
import json
import shutil
import subprocess
from urllib.parse import urlsplit

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from .. import clips
from ..server import UPLOAD_SERVICE_KEY, create_app
from .test_server import config


def test_filter_bundle_and_bound_decompression():
  data = {
    "v": 1, "fps": 20, "frames": 20, "gps": "private",
    "series": {"angle": [0] * 20, "v": [1] * 20, "location": [2] * 20},
    "meta": {"camera": {"width": 1928, "height": 1208, "focal": 2648}, "calib": {"height": 1.22, "rpy": [0] * 3}},
    "model": {"frames": [{"p": [[50], [0], [0]], "gps": "private"}] * 20},
  }
  encoded = gzip.compress(json.dumps(data).encode())
  filtered = clips.bundle(encoded, 20, "", "")
  assert b"private" not in filtered and b"location" not in filtered
  assert len(json.loads(filtered)["paths"]) == 20
  for invalid in (encoded[:-2], gzip.compress(b"x" * (9 * clips.MIB)), b"bad"):
    with pytest.raises(web.HTTPBadRequest):
      clips.bundle(invalid, 20, "", "")
  with pytest.raises(web.HTTPBadRequest):
    clips.bundle(encoded, 21, "", "")


def test_clip_upload_is_scoped(tmp_path):
  async def run():
    app = create_app(config(tmp_path), start_cleanup=False)
    async with TestClient(TestServer(app)) as client:
      base = "/clip/api/v1/clips"
      spec = {"device": "testdevice", "video": "ts", "sources": [{"first": 0, "last": 39, "total": 40}]}
      assert (await client.post(base, json={**spec, "sources": [{"first": 0, "last": 1200, "total": 1201}]})).status == 400
      info = await (await client.post(base, json=spec)).json()
      path = base + "/" + info["id"]
      auth = {"Authorization": "Bearer " + info["token"]}
      assert (await client.get(urlsplit(info["url"]).path)).status == 404
      assert (await client.put(path + "/source/0", data=b"x")).status == 401
      assert (await client.put(path + "/source/1", headers=auth, data=b"x")).status == 400
      assert (await client.put(path + "/data", headers=auth, data=b"invalid")).status == 400
      assert (await client.post(path + "/finish", headers=auth)).status == 400
      assert (await client.post(path + "/delete", headers={"X-Delete-Key": info["token"]})).status == 403
      assert (await client.post(path + "/delete", headers={"X-Delete-Key": info["deleteKey"]})).status == 200

  asyncio.run(run())


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="needs FFmpeg")
def test_device_to_nas_clip(tmp_path, monkeypatch):
  import zstandard
  from openpilot.selfdrive.ssikssik.server.features.dashcam import share
  from openpilot.selfdrive.ssikssik.server.tests.test_dashcam_share import ROUTE, synthetic_segment

  monkeypatch.setenv("CARROT_CLIP_SHARE_URL", "https://other.example")
  assert share.share_server_url() == clips.ORIGIN
  segment = ROUTE + "--3"
  video = tmp_path / segment
  video.mkdir()
  subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=20",
                  "-t", "3", "-an", "-c:v", "libx264", "-bf", "0", "-f", "mpegts", str(video / "qcamera.ts")], check=True)
  subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(video / "qcamera.ts"), "-c", "copy", str(video / "qcamera.mp4")], check=True)
  data = b"".join(event.to_bytes() for event in synthetic_segment())
  (video / "rlog.zst").write_bytes(zstandard.ZstdCompressor().compress(data))
  job = {"segment": segment, "start": 0.5, "end": 2.5, "title": "테스트", "note": "감속", "device": "d" * 20}
  state = str(tmp_path / "device.json")
  cfg = config(tmp_path)

  async def run():
    async with TestClient(TestServer(create_app(cfg, start_cleanup=False))) as client:
      server = str(client.make_url("/clip"))
      await share.run_share(job, root=str(tmp_path), server=server, onroad=lambda: False, shares_path=state, poll_interval=0.02)
      assert job["phase"] == "ready", job
    entry, = share.load_shares(state)
    assert "deleteKey" not in share.public_share(entry)
    link = urlsplit(job["url"]).path
    output = cfg.storage_root / "clips" / entry["id"]
    assert {f.name for f in output.iterdir()} == {"video.mp4", "data.json"}
    assert not (cfg.db_path.parent / "clip-work" / entry["id"]).exists()
    assert entry["expiresAt"] - entry["created"] in range(604795, 604801)
    probe = await asyncio.to_thread(subprocess.check_output, ["ffprobe", "-v", "error", "-show_entries", "stream=nb_frames,codec_name",
                                     "-of", "json", str(output / "video.mp4")])
    assert json.loads(probe)["streams"] == [{"codec_name": "h264", "nb_frames": "40"}]
    app = create_app(cfg, start_cleanup=False)
    async with TestClient(TestServer(app)) as client:
      page = await client.get(link)
      assert page.status == 200 and "모델 의도" in await page.text()
      values = await (await client.get(link + "/data.json")).json()
      assert values["frames"] == 40 and values["series"]["angle"] == list(range(50, 250, 5))
      assert values["note"] == "감속" and "meta" not in values
      partial = await client.get(link + "/video.mp4", headers={"Range": "bytes=0-15"})
      assert partial.status == 206 and len(await partial.read()) == 16
      for name in ("qcamera.ts", "fcamera.hevc", "rlog.zst", "source/0"):
        assert (await client.get(link + "/" + name)).status == 404
      with app[UPLOAD_SERVICE_KEY]._connect() as db:
        db.execute("UPDATE clips SET expires=0")
      await app[UPLOAD_SERVICE_KEY].cleanup()
      for name in ("", "/video.mp4", "/data.json"):
        assert (await client.get(link + name)).status == 404
      assert output.exists()
      assert await share._server_delete(str(client.make_url("/clip")), entry["id"], entry["deleteKey"]) is None
      assert not output.exists() and (video / "rlog.zst").exists()

  asyncio.run(run())


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="needs FFmpeg")
def test_two_original_pieces_and_decoded_frame_guard(tmp_path):
  binary = clips.ffmpeg_binary()
  for i, color in enumerate(("red", "blue")):
    subprocess.run([binary, "-loglevel", "error", "-f", "lavfi", "-i", f"color=c={color}:size=160x96:rate=20",
                    "-t", "2", "-an", "-c:v", "libx265", "-x265-params", "bframes=0:pools=1:log-level=error",
                    "-f", "hevc", str(tmp_path / str(i))], check=True)
  pieces = [{"first": 23, "last": 39, "total": 40}, {"first": 0, "last": 12, "total": 40}]
  output = tmp_path / "clip.mp4"
  asyncio.run(clips.render(tmp_path, output, pieces, "hevc"))
  info = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "stream=nb_frames,r_frame_rate",
                                  "-of", "json", str(output)])
  assert json.loads(info)["streams"] == [{"nb_frames": "30", "r_frame_rate": "20/1"}]
  pieces[0]["total"] = 41
  with pytest.raises(ValueError, match=r"mismatch.*exit=0, decoded=\[40, 40\], expected=\[41, 40\]"):
    asyncio.run(clips.render(tmp_path, tmp_path / "bad.mp4", pieces, "hevc"))

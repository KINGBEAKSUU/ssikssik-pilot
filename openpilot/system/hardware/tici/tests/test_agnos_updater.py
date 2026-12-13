import json
import os
import requests
from urllib.parse import urlsplit

TEST_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)))
MANIFEST = os.path.join(TEST_DIR, "../agnos.json")


class TestAgnosUpdater:

  def test_manifest(self):
    with open(MANIFEST) as f:
      m = json.load(f)

    for img in m:
      r = requests.head(img['url'], allow_redirects=True, timeout=15)
      r.raise_for_status()
      if urlsplit(img['url']).hostname == 'github.com':
        assert img['url'].endswith('.img.xz')
        assert r.headers['Content-Type'] in ("application/x-xz", "application/octet-stream")
        assert int(r.headers['Content-Length']) == img['compressed_size']
      else:
        assert r.headers['Content-Type'] == "application/x-xz"
      if not img['sparse']:
        assert img['hash'] == img['hash_raw']

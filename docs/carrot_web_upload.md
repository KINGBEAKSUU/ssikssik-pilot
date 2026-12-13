# ssikssik pilot NAS uploads

Dashcam uploads, onroad diagnostics, crash reports, recovery logs and Vision
diagnostics use only `https://logs.ssikssik.synology.me`. The receiver issues a
short-lived session bound to the device ID and source IP. The upload address
in **Tools > Web settings > Web upload** is read-only. **Test connection**
checks the health endpoint and requests a test session.

Previous web settings and environment overrides cannot redirect an upload.
Upload requests reject HTTP redirects. The automatic onroad report includes
`tmux.log` and `toggle_values.json`. Vision diagnostics include the console
and server snapshot in one text file.

Uploads use three concurrent HTTPS streams per device by default, configurable
from one to six with `CARROT_WEB_UPLOAD_CONCURRENCY`. There is no bandwidth
throttle.

Dashcam uploads offer a per-upload file scope before the size confirmation:
the default sends one original `qcamera` and one `rlog`; **All files in selected
folders** also includes `ecamera`, `fcamera`, `qlog`, and every other regular
file directly in those segment folders. Subdirectories and symlinks are not
followed. A usable `rlog` remains required. The summary, transfer byte totals,
and completion manifest use the selected scope. The choice is not saved for
future uploads, and requests without `includeAllFiles: true` keep the default.

## 구간별 7일 공유

기존 프로젝트의 **YAML 구성**을 [File Station용 수신기](../tools/carrot_upload_server/compose.filestation.yml)로
업데이트한 뒤 콤마에서 새 버전을 사용하세요. 기존 폴더와 볼륨, 역방향 프록시 설정을 유지하세요.
이전 수신기에서도 업로드는 가능하지만 공유 링크는 발급되지 않습니다.

1. 로그 화면에서 구간과 전송할 파일을 선택하고 필요하면 주행 상황을 500자 이내로 적습니다.
2. 전송 확인창에서 기본으로 선택된 **7일 공유 링크 만들기**를 해제하면 NAS에만 저장됩니다.
3. 전송 결과에서 **Open**을 누르면 그 구간의 다운로드 페이지가 열립니다.
   **복사**는 주행 상황, 전송 시각, 차종, 동글 ID, 시리얼, 브랜치, 커밋과 구간별 결과를 복사합니다.
   외부로 보내기 전에 기기 정보와 링크를 확인하세요.

링크를 받은 사람은 로그인 없이 발급 시점부터 7일간 해당 구간에서 이번에 받은
주행 로그와 전방 영상만 내려받을 수 있습니다. 로그에 위치와 차량 정보가,
영상에 녹음된 소리가 포함될 수 있습니다. 만료되어도 NAS 원본과 이미 내려받은 파일은 남습니다.
같은 이름으로 다시 업로드하면 이전 링크로 교체된 파일을 받을 수 없습니다.
기존 파일이나 자동 진단 전송에는 링크를 발급하지 않습니다.

## API and protection policy

- `GET /api/v1/health` is public and reports readiness and limits.
- `POST /api/v1/session` validates a Dongle ID and returns a random,
  short-lived session bound to that device and source IP.
- `PUT /api/v1/upload/{device}/{segment}/{filename}` streams one file. The
  client sends `X-File-Size`; the server writes to a temporary file, verifies
  the exact size, fsyncs it, and atomically renames it.
- `POST /api/v1/complete` stores the manifest. An explicit `share: true` returns
  a random token for each successful segment with an rlog receipt from this
  session, plus a common Unix expiry time. The manifest contains no tokens.
- `GET /s/{token}` lists that segment's permitted downloads. Each
  `GET /s/{token}/{filename}` checks expiry and file identity again. The
  receiver stores only token hashes. Protect proxy logs that may contain URLs.
- `POST /api/v1/tmux/upload` accepts the tmux log and optional settings file as
  multipart data.

The deployed defaults are:

- 1 GiB per Dongle ID per UTC day
- 8 GiB per source IP per UTC day
- no transfer-speed limit
- 3 concurrent uploads per device and 16 globally
- 512 MiB maximum per dashcam file and 16 MiB per tmux request
- 10 GiB free-space floor; existing files are never deleted automatically
- strict device, segment, filename, file-type, and path-confinement checks

There is no directory listing or direct access by storage path. Uploaded files are never executed.
Session issuance is automatic for clients with a valid device ID format.
Any installation that can reach the server can upload.

## DSM deployment with direct File Station storage

Use the standalone [receiver YAML](../tools/carrot_upload_server/compose.filestation.yml)
in the **ssikssik-upload** project. The file embeds the server for DSM's
single-file editor. The packaging test checks it against the Python source.

1. In File Station, check that `docker/ssikssik-upload/logs` exists, belongs
   to a regular DSM user and is private. The receiver needs write access.
   A root-owned or anonymous directory fails startup. Leave existing files
   in place. Folder ownership alone may not grant access through a DSM ACL.
   In File Station check Properties > Permission on `logs`. Allow its owner
   read/write access on this folder, its subfolders and files. The process
   does not inherit the DSM user's supplementary groups. Avoid granting
   access to Everyone or changing the entire docker share.
2. If the old `ssikssik-files` copy project is installed, stop it and
   disable its automatic restart. Wait for active uploads to finish.
3. Edit the existing **ssikssik-upload** project's YAML and redeploy it
   in place. Keep the project path `docker/ssikssik-upload`. Do not clean
   or delete the project or remove the old volume. For a new installation
   create the receiver project in that directory with Web Station disabled.
4. The storage and dependency containers exit after setup. The receiver
   drops privileges to the folder owner before importing the server. It
   tests writes under `routes` and `main` before accepting traffic. Check
   its log for `File Station direct storage ready` and the listening port.
   If the probe gets permission denied, the receiver stays offline and
   retries every 15 seconds in the same process. The proxy may return 502
   while it waits. Once the owner can write, startup resumes automatically.
   Keep the same folder owner so the private database remains accessible.
5. Keep the reverse proxy from HTTPS `logs.ssikssik.synology.me` on port
   443 to `http://127.0.0.1:18080`. Leave the DSM management hostname and
   public ports unchanged. Check that `/api/v1/health` returns JSON with
   `ok: true` and `service: "carrot-upload"`. Check an uploaded segment
   and a diagnostic in File Station to confirm the destination.

The receiver streams new files directly into the project's `logs` directory.
Temporary files are renamed there after validation. There is no second log
store, copy job or backfill. Paths relative to that directory are:

- Drive logs and video: `routes/<CarName> <DongleID>/<segment>/`
- Diagnostics and settings: `<GitBranch>/<CarName> <DongleID>/`

The old `ssikssik-upload_upload_logs` volume stays detached. Files already
exported to File Station stay there. As before, a new upload to the same
path replaces the file. Sessions, daily counters and completion manifests
use a separate private `receiver_state` volume. Switching from the old
layout starts new sessions and counters once. Later restarts reuse them.

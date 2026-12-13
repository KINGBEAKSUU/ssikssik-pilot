# 콤마 4 블루투스 시험판 설치와 복귀

**기본 OS는 공식 AGNOS 20.8입니다.** 공식 20.8은 커널의 블루투스 기능이 꺼져 있고 BlueZ도 없어 리모컨과 OBD 동글을 검색할 수 없습니다. 씩씩파일럿 앱만 업데이트하면 웹 설정에 이 상태와 설치 안내가 표시됩니다. OS는 자동으로 바뀌지 않습니다.

[20.8-ssikssik-bt2 시험판과 SHA256SUMS](https://github.com/ssikssik/ssikssik-pilot/releases/tag/agnos-20.8-ssikssik-bt2) · [설치 도구](install.py) · [이미지 목록 및 해시](agnos-bt2.json)

| 이미지 | 포함된 블루투스 기능 |
| --- | --- |
| 공식 20.8 | 블루투스 지원 없음 |
| 기존 20.8-ssikssik-bt1 | 리모컨과 BLE용 기본 구성. 클래식 OBD용 RFCOMM 없음 |
| 시험판 20.8-ssikssik-bt2 | WCN3990 커널 지원, BlueZ 5.72, 리모컨과 BLE, PIN을 쓰는 클래식 OBD용 RFCOMM 소켓과 서비스 검색 도구 |

실제 콤마 4의 bt2 부팅, 물리 리모컨의 버튼 입력, 차량 OBD 통신은 아직 검증하지 않았습니다. 두 장치를 함께 쓸 때는 리모컨 연결을 보존하기 위해 어댑터를 BLE 전용으로 재시작하지 않습니다. 일부 듀얼 모드 동글은 이때 BLE 연결이 실패할 수 있습니다.

## 설치 전 확인

- 콤마 4(mici)에서 씩씩파일럿을 이 도구가 포함된 버전으로 업데이트하세요. 부팅이 끝나고 홈 화면이 나올 때까지 기다리세요.
- 차량 하네스에서 콤마를 완전히 분리하세요. 작업이 끝날 때까지 안정적인 별도 전원과 인터넷 연결을 유지하세요. 다운로드는 약 420 MiB입니다. 다른 OS 업데이트가 진행 중이면 먼저 끝내세요.
- **비활성 슬롯의 기존 boot와 system은 덮어씁니다.** 그 슬롯에 보관할 OS가 있으면 진행하지 마세요. 현재 부팅한 OS는 복귀용으로 남겨 둡니다. 부트로더와 무선 펌웨어는 변경하지 않습니다.
- 아래 명령은 콤마의 터미널에서 실행합니다. 인수가 없으면 기종, 슬롯 구성, 이미지 해시만 확인합니다. 양쪽 슬롯의 부트로더가 공식 20.8과 일치하고 현재 슬롯이 공식 20.8 또는 씩씩파일럿 bt1의 원본 이미지 쌍이어야 합니다. 기기 상태나 해시가 맞지 않으면 멈추고 원인을 확인하세요.

```sh
cd /data/openpilot
PYTHONPATH=/data/openpilot /usr/local/venv/bin/python tools/agnos/c4_bluetooth/install.py
```

## 시험판 선택 설치

검사가 끝나면 같은 터미널에서 아래 명령을 실행하세요. 웹 설정에서는 OS 설치를 실행할 수 없습니다.

```sh
PYTHONPATH=/data/openpilot /usr/local/venv/bin/python tools/agnos/c4_bluetooth/install.py --install
```

설치 도구가 시동과 주행보조가 꺼졌는지, 하네스가 분리됐는지, CAN 수신이 없는지 확인합니다. 두 파일의 길이와 SHA-256을 확인한 뒤 기록합니다. 압축 해제 결과와 기록한 내용을 다시 검증한 뒤에만 다음 부팅 슬롯을 바꿉니다. 실행 중 전원을 끄지 마세요.

**슬롯 전환 완료**가 표시되면 콤마 메뉴에서 재부팅하세요. 인수 없이 검사 명령을 다시 실행해 **현재 bt2 사용 중**을 확인하세요. 웹 설정의 **도구 → 블루투스**에서 블루투스를 켜고 장치를 페어링 모드로 바꾼 뒤 **검색**을 누르세요. 처음 켤 때는 무선 장치 초기화에 시간이 걸립니다.

## 이전 OS로 복귀

bt2로 부팅한 상태에서 설치 전과 같은 별도 전원 조건을 갖추고 실행하세요. 반대 슬롯에 남은 공식 20.8 또는 bt1을 확인한 뒤 다음 부팅 대상으로 지정합니다. 성공 메시지가 나오면 메뉴에서 재부팅하세요. 이 명령은 bt2가 부팅돼야 실행할 수 있습니다. 다른 OS 업데이트가 이전 슬롯을 덮어쓰면 이 방법으로 복귀할 수 없습니다.

```sh
cd /data/openpilot
PYTHONPATH=/data/openpilot /usr/local/venv/bin/python tools/agnos/c4_bluetooth/install.py --rollback
```

## 이미지 구성과 무결성

설치 도구에는 배포 목록의 SHA-256이 고정돼 있습니다. 직접 다운로드한 경우 시험판의 네 파일을 한 디렉터리에 두고 `sha256sum -c SHA256SUMS`로 두 이미지와 목록을 확인할 수 있습니다. 서로 다른 버전의 boot와 system을 조합하지 마세요.

기본적으로 라디오는 꺼져 있습니다. 부팅 시 공식 `boot.service`가 데이터를 마운트한 뒤 `/data/bluetooth/ENABLED`를 확인합니다. 이전에 켜 둔 기기는 그 설정을 따릅니다. 현재 슬롯의 블루투스 펌웨어를 읽기 전용으로 마운트하고 페어링 정보는 `/data/bluetooth`에 보존합니다. GPS는 ttyHS0, 블루투스는 ttyHS1을 사용합니다.

앱의 OS 검사에 맞춰 `/VERSION`은 `20.8`을 유지합니다. 변형 이미지는 `/etc/ssikssik-bluetooth-release`의 `VARIANT=20.8-ssikssik-bt2`로 구분합니다. 이후 다른 AGNOS를 설치하면 해당 이미지의 블루투스 지원 여부가 적용됩니다.

## 다시 빌드하기

ARM64 Ubuntu 20.04 가상 머신에서 실행한다. 빌드와 이미지 검사는 루프 마운트가 가능한 환경과 임시 디스크 여유 공간 약 30 GB를 사용한다. 공식 커널 빌더와 같은 GCC, make, ccache, bc, flex, bison, Python 2(`python`), Python 3, libssl-dev, libelf-dev 및 openssl을 준비한다. 이미지 작업에는 android-sdk-libsparse-utils, device-tree-compiler, e2fsprogs, util-linux, curl, git, xz-utils가 필요하다.

한 디렉터리에 다음 입력 파일을 둔다.

- 공식 20.8의 `boot`, `system` XZ 파일을 아래 매니페스트에서 받아 각각 `stock-boot.img.xz`, `stock-system.img.xz`로 저장한다. [공식 0.11.3 매니페스트](https://github.com/commaai/openpilot/blob/825e2ae257c71c006870175b6ad510b2e501dfe2/openpilot/common/hardware/comma/agnos.json)
- Ubuntu Noble arm64 저장소에서 `bluez_5.72-0ubuntu5.8_arm64.deb`와 `rfkill_2.39.3-9ubuntu6.7_arm64.deb`를 준비한다. 두 패키지와 입력 이미지의 해시를 빌드 중 검사한다.

```sh
sudo ./build.sh /path/to/inputs /path/to/new-output
```

결과는 서명된 `boot.img.xz`, Android sparse 형식의 `system.img.xz`, 압축 파일의 `SHA256SUMS`이다. 두 이미지는 한 쌍이다. 빌드 스크립트는 로컬 파일을 생성한다. 실제 기기의 부팅과 무선 리모컨 페어링은 별도 하드웨어 검증 항목이다.

## 검증 범위와 출처

- `check-boot.py`는 순정·빌드 이미지의 서명, 부팅 인자, 내장 커널 설정, 콤마 4 기기 트리의 GPS·블루투스 UART를 검사한다.
- 시스템 이미지는 압축을 해제하고 원시 ext4로 복원해 원본 빌드 출력과 바이트 단위로 비교한다. `e2fsck`, ARM64 실행 파일과 라이브러리, systemd 서비스, D-Bus 설정을 확인한다. `test-slots.sh`는 슬롯 누락과 중복을 포함한 펌웨어 선택을 검사한다.
- 별도 ARM64 VM에서 BlueZ의 가상 컨트롤러 두 개(`btvirt -l2`)를 사용해, 씩씩파일럿의 실제 D-Bus 클라이언트가 `comma` 계정으로 검색·페어링·신뢰 등록을 수행하는지 확인했다. 가상 장치 사이에서 RFCOMM 소켓 양방향 통신도 확인했다. 이 시험은 가상 머신의 커널을 사용한다.
- 실제 배포할 boot와 system을 임시 파일에 기록해 전체 해시 대조, 중복 설치 방지, 공식 20.8 복귀를 모의 시험했다. 슬롯 전환 명령과 기기 상태는 모의 처리했다.
- [공식 AGNOS 빌더](https://github.com/commaai/agnos-builder/tree/65b6cbf5e23514a2fed1c1ee79687364fda1e150), [공식 SDM845 커널](https://github.com/commaai/agnos-kernel-sdm845/tree/17cbf506c481e84827f309d5f55f7df71a0694f7), [당근 WCN3990 패치와 초기화 코드](https://github.com/ajouatom/agnos-builder/tree/f5b3f77e59f1917f95e0752630ca08050463eede).

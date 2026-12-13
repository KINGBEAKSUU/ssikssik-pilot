# 콤마 4 블루투스 OS 자동 업데이트와 복귀

씩씩파일럿 `main`의 콤마 4 기본 OS는 **AGNOS 20.8-ssikssik-bt2**입니다. 일반 OS 업데이트는 [콤마 4 이미지 목록](../../../openpilot/system/hardware/tici/agnos.json)의 공식 20.8 펌웨어 5개와 bt2의 boot·system을 사용합니다. 다른 기종의 이미지 선택은 유지합니다.

[bt2 시험판과 SHA256SUMS](https://github.com/ssikssik/ssikssik-pilot/releases/tag/agnos-20.8-ssikssik-bt2) · [설치 도구](install.py) · [배포 이미지 해시](agnos-bt2.json)

| 현재 이미지 | 업데이트 동작 |
| --- | --- |
| 공식 20.8 | 블루투스 지원이 빠져 있어 주차 조건이 맞을 때 bt2를 자동 설치합니다. |
| 20.8-ssikssik-bt1 | 리모컨과 BLE에 클래식 OBD용 RFCOMM이 추가되는 bt2를 같은 방식으로 설치합니다. |
| 20.8-ssikssik-bt2 | 이미 적용된 상태입니다. 다시 설치하지 않습니다. |
| 20.8로 OS 버전 업그레이드가 필요한 콤마 4 | 기존 부팅 시 AGNOS 업데이트 절차로 bt2를 받습니다. 이 절차에는 자체 재부팅이 포함됩니다. |

bt2에는 WCN3990 지원, BlueZ 5.72, RFCOMM 소켓과 서비스 검색 도구가 포함됩니다. 실제 콤마 4의 bt2 부팅, 물리 리모컨의 버튼 입력과 차량 OBD 통신은 아직 검증하지 않았습니다. 리모컨 연결을 유지하기 위해 공유 어댑터를 BLE 전용으로 재시작하지 않습니다. 일부 듀얼 모드 동글은 이때 BLE 연결이 실패할 수 있습니다.

## 공식 20.8 또는 bt1에서 업데이트하기

**비활성 슬롯에 남아 있던 예전 OS가 교체됩니다.** 현재 실행 중인 OS는 복귀용으로 남깁니다. 이 전환에서는 부트로더와 무선 펌웨어를 변경하지 않습니다. 비활성 슬롯의 이전 OS를 보존해야 한다면 업데이트 전에 백업하세요.

1. 평소처럼 씩씩파일럿을 업데이트하세요. 처음에는 새 앱이 실행돼야 자동 설치 기능이 동작합니다. 파일만 받은 경우에는 앱을 다시 시작하세요.
2. 차량 케이블은 그대로 두어도 됩니다. 안전하게 주차하고 P단에서 시동과 READY를 끈 뒤 콤마 전원과 인터넷을 유지하세요. 안정적인 별도 전원도 가능합니다. 다운로드는 약 420 MiB입니다.
3. 확인창 없이 설치됩니다. **웹 설정 → 도구 → 블루투스**에서 상태를 확인하세요. 설치 중 전원을 끄지 마세요. 설치가 끝나도 bt2 설치 도구가 콤마를 재부팅하지 않습니다.
4. **bt2 설치 완료**가 표시되면 다음에 콤마가 재부팅될 때 적용됩니다. 재부팅 뒤 같은 웹 설정에서 블루투스를 켜고 장치를 페어링 모드로 바꾼 뒤 검색하세요.

설치 도구는 판다 시동 신호와 주행·제어 상태를 읽습니다. P단이나 계기판의 READY 표시를 직접 판독하지 않습니다. 차량에 연결된 경우 전압이 11.8V 미만이거나 확인되지 않으면 보류합니다. 하네스 상태와 CAN 수신 누적값이 안정적이어야 하며 다운로드와 기록 사이, 슬롯을 바꾸기 직전에 다시 확인합니다. 시동이 꺼진 뒤에도 차량 통신이 남아 있으면 잠시 기다리세요.

주행 상태에서는 관리자가 설치 작업을 중지합니다. 오프로드로 전환된 뒤 약 15초부터 설치를 시도하고, 조건이 맞지 않거나 네트워크가 끊기면 대기 후 다시 시도합니다. 파일 크기와 SHA-256, 기록한 이미지 전체를 확인한 뒤 다음 부팅 대상을 바꿉니다. 이전 슬롯으로 직접 돌아갔거나 부팅 실패로 이전 OS에 복귀한 경우에는 자동 설치를 반복하지 않습니다.

## 수동 확인과 복귀

아래는 자동 설치가 보류되었을 때 콤마 터미널에서 사용하는 명령입니다. 인수가 없으면 기종과 이미지를 검사합니다. 전환에는 양쪽 슬롯의 공식 20.8 부트로더와 현재 슬롯의 공식 20.8 또는 씩씩파일럿 bt1 원본 이미지 쌍이 필요합니다. 구성이 다르면 설치를 중단합니다.

```sh
cd /data/openpilot
PYTHONPATH=/data/openpilot /usr/local/venv/bin/python tools/agnos/c4_bluetooth/install.py
```

bt2로 부팅한 상태에서 이전 슬롯의 공식 20.8 또는 bt1으로 돌아가려면 같은 주차 조건에서 아래 명령을 실행하세요. 다음 부팅 대상만 바뀝니다. 다른 업데이트가 이전 슬롯을 덮어썼거나 bt2가 부팅되지 않을 때는 이 명령으로 복귀할 수 없습니다.

```sh
cd /data/openpilot
PYTHONPATH=/data/openpilot /usr/local/venv/bin/python tools/agnos/c4_bluetooth/install.py --rollback
```

복귀 후 다시 bt2를 설치하고 싶다면 같은 명령에서 `--rollback`을 `--install`로 바꾸세요. 수동 설치에도 같은 상태 검사와 해시 검증을 적용합니다.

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
- [공식 AGNOS 빌더](https://github.com/commaai/agnos-builder/tree/65b6cbf5e23514a2fed1c1ee79687364fda1e150), [공식 SDM845 커널](https://github.com/commaai/agnos-kernel-sdm845/tree/17cbf506c481e84827f309d5f55f7df71a0694f7), [씩씩 WCN3990 패치와 초기화 코드](https://github.com/ajouatom/agnos-builder/tree/f5b3f77e59f1917f95e0752630ca08050463eede).

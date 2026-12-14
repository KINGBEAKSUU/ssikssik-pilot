# ssikssik-pilot

`main`은 사용자 [carrot-ssikssik](https://github.com/ssikssik/openpilot/tree/carrot-ssikssik)에서 시작했습니다. EV4 조향, 가감속 플래너, vNAVI는 해당 브랜치를 따릅니다.

- 콤마 4 기본 OS는 공식 AGNOS 20.8 기반 [20.8-ssikssik-bt2 시험판](https://github.com/ssikssik/ssikssik-pilot/releases/tag/agnos-20.8-ssikssik-bt2)입니다. 기본 내부 주행 모델은 Springbock이고 운전자 모니터링 모델도 공식 openpilot 0.11.3에서 가져왔습니다. [공식 소스](https://github.com/commaai/openpilot/tree/825e2ae257c71c006870175b6ad510b2e501dfe2)
- **기존 콤마 4의 공식 20.8과 bt1**은 새 앱 실행 후 주차·시동 OFF 조건이 확인되면 차량 케이블을 연결한 채 bt2를 자동 설치합니다. 비활성 슬롯의 이전 OS가 교체되며 다음 재부팅 때 적용됩니다. 실기 부팅과 페어링은 아직 검증하지 않았습니다. [설치 조건과 복귀 방법](tools/agnos/c4_bluetooth/README.md)
- 콤마 내부 모델은 웹 설정의 **도구 → 모델 변경 → 다음 부팅 내부 모델**에서 Springbock, CD210, Cheddar, DTR6 중 하나를 선택합니다. 주차 후 시동을 끄고 콤마를 재부팅하면 적용됩니다. [DTR6 원본과 빌드 방법](openpilot/selfdrive/modeld/models/README.md)
- 젯슨에는 기존 씩씩파일럿의 USB 젯링크를 사용합니다. 콤마 4 개발자 설정 또는 웹 모델 설정에서 USB를 켜고 주행 전에 모델을 선택합니다. 기본 39개에 N16 3종이 포함됩니다. [젯슨 서버 설치와 신규 모델 등록](https://github.com/ssikssik/ssikssik-jetson#콤마에서-신규-모델-받기)을 참고하세요. [이전 저장소](https://github.com/ssikssik/ssikssik-pilot-old)

**젯슨 기존 사용자**는 [서버 버전 확인과 업데이트 방법](https://github.com/ssikssik/ssikssik-jetson/blob/main/upgrade.md)을 먼저 확인하세요. `n16.3` 이하는 서버만 한 번 설치하고, `n16.4`와 `n16.5`는 시동을 끈 뒤 콤마에서 자동으로 업데이트합니다.

## 젯링크 신규 모델

1. 젯슨에 호환 서버를 설치하고 콤마에 인터넷을 연결한 뒤 **Jetlink USB**를 켭니다. 시동을 끄거나 시동이 켜진 상태에서 P단으로 정차하면 처음 목록을 확인하고 이후 6시간마다 갱신합니다. 실패하면 기존 목록을 유지하고 5분 뒤 다시 시도합니다.
2. 콤마에서 **Jetlink 모델 → 신규 모델**을 열거나 웹 설정에서 모델을 선택합니다. 추가된 호환 모델이 있을 때만 신규 그룹이 보입니다. 이미 메뉴를 열어 두었다면 다시 열어 보세요.
3. 젯슨에 모델이 없으면 콤마가 선택한 파일만 받아 SHA-256을 검증하고 USB로 전송합니다. 젯슨이 TensorRT 엔진을 빌드하거나 기존 엔진을 로드합니다. 준비가 끝날 때까지 정차 상태에서 전원과 연결을 유지하세요. P단에서는 차량이 멈추고 제어가 해제된 상태가 0.5초 이상 확인되어야 합니다. 주행 중 웹에서 고르면 다음 주차 시점까지 예약됩니다.
4. P단 작업 중에는 내부 모델이 출력을 유지합니다. P단을 벗어나거나 차량 신호가 끊기면 콤마는 전송을 중단합니다. 젯슨에서 이미 시작한 빌드는 계속될 수 있습니다. 다시 P단에 정차하면 남은 작업을 시도합니다. 시동을 켤 때 Jetlink USB가 꺼져 있었다면 설정과 모델 준비는 P단에서도 가능하고 실제 젯링크 추론은 다음 시동부터 시작합니다.

## 업데이트와 호환성

웹 화면과 내부 모듈은 `ssikssik` 이름을 사용합니다. 기존 설정과 백업은 그대로 읽습니다. 웹 터미널에서 `ssikssik help`로 명령을 확인할 수 있습니다. 기존 `carrot` 명령도 지원합니다.

- 설정 파일은 [ssikssik_settings.json](openpilot/selfdrive/ssikssik_settings.json)입니다. 저장된 설정 키와 `/data/carrot`의 사용자 데이터 경로는 유지합니다.
- 외부 내비와 주행 로그의 메시지 이름, NAS 업로드 형식, 블루투스 기기 식별자, 안드로이드 패키지 이름은 기존 연결을 위해 유지합니다.
- [NAS 수신 서버](tools/ssikssik_upload_server/) · [로그 업로드 안내](docs/ssikssik_web_upload.md) · [웹 터미널 명령](openpilot/selfdrive/ssikssik/server/terminal_commands/README.md)

## 사용 전 확인

ssikssik-pilot은 comma.ai가 공식적으로 지원하는 배포판이 아닙니다. 차량 제어와 운전자 모니터링 동작은 공식 openpilot과 다를 수 있습니다.

차량에 설치되는 소프트웨어의 변경 또는 사용은 국가와 지역, 차량 구성에 따라 법률, 자동차 안전기준, 검사 및 보험 조건의 적용을 받을 수 있습니다.

대한민국 자동차관리법은 자동차의 안전한 운행에 지장을 줄 수 있는 소프트웨어의 임의 변경·설치·추가 또는 삭제를 제한합니다. 자세한 내용은 [국가법령정보센터의 자동차관리법](https://www.law.go.kr/lsInfoP.do?chrClsCd=010102&lsId=001747&lsiSeq=260419&viewCls=lsRvsDocInfoR)을 확인하세요.

ssikssik-pilot은 개발 중인 운전자 보조 소프트웨어이며 인증된 완성차 부품이나 자율주행 제품이 아닙니다. 이 저장소는 특정 차량에 대한 적합성, 법적 적합성 또는 안전성을 보증하지 않습니다. 사용자는 적용되는 법률과 규정을 직접 확인하고 자신의 장치, 설치, 설정 및 사용에 대한 책임을 부담합니다. 이 안내는 법률 자문이 아닙니다.

## 개발자 크레딧

**ssikssik-pilot**은 **comma.ai와 openpilot 기여자**가 만든 기반 위에 **ajouatom과 CarrotPilot 기여자**가 개발한 기능을 담았습니다. **ssikssik**은 `carrot-ssikssik`을 바탕으로 EV4 지원, 콤마 4 화면과 젯슨 연동을 통합했습니다.

- **Zeph Leggett와 zoompilot 기여자**가 개발한 Jetlink를 젯슨 연결에 사용합니다.
- **leehyuk1108의 WIP-FR·Wayon**에서 주행 화면과 설정 화면을 가져왔습니다. 사각지대와 운전자 상태 표시에는 **Haibin Wen, SUNNYPILOT LLC와 sunnypilot 기여자**의 작업이 포함됩니다.

[기능별 출처와 전체 작성자 기록](CREDITS.md) · [Wayon·sunnypilot 원저작자 및 라이선스 고지](docs/third_party/sunnypilot-bsm-license.md)

> This project uses software from Haibin Wen and SUNNYPILOT LLC and is licensed under a custom license requiring permission for use.

---

[씩씩파일럿 사용 안내](docs/user/README.md) · [기반 프로젝트의 원본 문서](https://github.com/ajouatom/openpilot/tree/carrot-wip)

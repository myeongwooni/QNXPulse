# QNXPulse

**리눅스 C/C++ 코드를 QNX 8.0으로 옮길 때 무엇이 걸리는지 한 번에 짚어 주고, 필요한 QNX 산출물(`mkifs` IFS 빌드파일, 보안 정책, `qcc` CMake 툴체인)을 바로 만들어 주는 호스트 도구입니다.**

```
  legacy-linux-daemon  ·  6 files, 420 lines
  QNX 8.0 readiness  31/100  grade F (Linux-only, port required)
  penalty 225.1  ·  evidence bonus 2  ·  critical 10, high 18, medium 12
```

RTOS로의 포팅은 컴파일러 문제가 아닙니다. 코드는 컴파일되는데, 그 주변이 무너집니다. QNX에는 없는 준비(ready) 디스크립터 네 개, 매 틱마다 `malloc`하는 1 kHz 루프, 낮은 우선순위 스레드가 높은 우선순위 스레드를 막는 뮤텍스, 빌드파일이라는 별도 언어로 써야 하는 이미지, 그리고 어떤 프로세스가 어떤 채널에 붙을 수 있는지 정하는 보안 정책. QNXPulse는 이걸 한 번의 스캔으로 찾아 점수로 만들고, QNX 쪽 산출물까지 씁니다.

* **규칙 43개** — 모두 QNX SDP 8.0 공식 문서 페이지에서 출발했습니다 ([출처 표](docs/QNX-REFERENCE.md))
* **의존성 0개** — Python 3.9+ 표준 라이브러리만 사용. 체크아웃에서 바로 `python3 -m qnxpulse`
* **출력 4종** — JSON, Markdown, 단일 HTML, 실시간 웹 대시보드
* **조언이 아니라 산출물** — 빌드파일 + 보안 정책 + 툴체인 + 빌드 스크립트를 만들고, 부팅 전에 검증

---

## 빠른 시작

```sh
git clone https://github.com/myeongwooni/QNXPulse.git && cd QNXPulse

python3 -m qnxpulse scan examples/legacy-linux-daemon        # 31/100
python3 -m qnxpulse scan examples/legacy-linux-daemon-qnx    # 100/100
python3 -m qnxpulse buildfile examples/legacy-linux-daemon-qnx --out qnx --name acq-daemon
python3 -m qnxpulse validate qnx
python3 -m qnxpulse serve                                     # http://127.0.0.1:8787
```

| 명령 | 하는 일 |
| --- | --- |
| `scan <dir>` | 정적 분석 → 준비도 점수, 발견 목록, `report.json/.md/.html` |
| `buildfile <dir>` | IFS 빌드파일, 보안 정책, `qnx800-toolchain.cmake`, `build-image.sh` 생성 |
| `validate <path>` | 빌드파일·정책·툴체인 검증 (파일 간 타입 교차 검사 포함) |
| `migrate <dir>` | 주석만 넣은 사본 + 순서가 정해진 포팅 계획 |
| `serve` | 로컬 대시보드: 스캔·비교·생성·검증·코랩을 한 화면에서 |
| `demo` | 예제 전체를 한 번에 돌려 결과물 생성 |
| `rules` / `doctor` | 규칙 목록 / 이 호스트가 QNX 이미지를 빌드할 수 있는지 확인 |

CI에서도 쓸 수 있습니다: `qnxpulse scan . --fail-under 80`은 점수가 기준보다 낮으면 종료 코드 1을 냅니다.

프로젝트 루트의 `.qnxpulseignore`에 한 줄에 하나씩 glob을 적으면(`#` 주석 허용) 그 경로는 스캔에서 빠집니다. 이 저장소는 일부러 이식 불가능하게 둔 리눅스 예제를 자기 점수에서 빼는 데 씁니다.

---

## 점수 계산

```
score = round(100 * 90 / (penalty + 90) + evidence_bonus)   (0~100으로 자름)
```

* **penalty** — 발견 하나마다 심각도 가중치(critical 18, high 10, medium 5, low 2)를 더하고, 같은 규칙이 반복되면 체감 비율로 줄어듭니다.
* **evidence_bonus** — 이미 들어 있는 QNX 요소(`ChannelCreate`, `MsgReceive`, `resmgr_attach`, `slog2_*`, `ionotify`, `procmgr_ability`, `PTHREAD_PRIO_INHERIT`, `TimerTimeout`, `ThreadCtl`, `CLOCK_MONOTONIC`)에 최대 +10.
* 유리함수 형태라 점수가 단조롭고 유계입니다. 30점짜리 프로젝트가 문제의 절반을 고치면 0에서 100으로 튀지 않고 70 근처로 올라옵니다.

등급: **A** 90 이상(QNX 8.0 대응 완료) · **B** 80 이상 · **C** 70 이상 · **D** 55 이상 · **F** 55 미만.

---

## 무엇을 찾는가

| 범주 | 규칙 수 | QNX 8.0에서 깨지는 예 |
| --- | ---: | --- |
| 리눅스 → QNX 이식성 | 21 | `epoll_*`, `inotify_*`(`libfsnotify.so`로 이동), `eventfd`, `signalfd`, `timerfd`, `prctl`, `clone`/`fork`, `io_uring`, `/proc`·`/sys` 경로, glibc 전용 함수, `itoa`(삭제됨), io-pkt/`devnp-*`(단종) |
| 실시간성 | 10 | 루프 안 `malloc`, `PTHREAD_PRIO_INHERIT` 없는 뮤텍스, 상대 시간 sleep, 기본 스케줄링 정책, `printf` 로깅, wall-clock 간격, 바쁜 대기, 타임아웃 없는 블로킹, 시그널 핸들러 안 비안전 호출 |
| 보안·권한 | 3 | root 가정, `mem_phys` 능력 없는 `mmap_device_memory`, `getenv` 기반 권한 판단 |
| 빌드·툴체인 | 8 | `-pthread`, `-lrt`/`-lpthread`/`-ldl`, C++11/14(지원 중단), `_QNX_SOURCE` 누락, 호스트 컴파일러, `CMAKE_SYSTEM_NAME QNX` 누락, 리눅스 pkg-config/rpath |
| 관측성 | 2 | slog2 대신 `syslog`, 계측 커널용 `TraceEvent` 없음 |

여기에 파일 하나로는 알 수 없는 프로젝트 단위 검사 5개(빌드파일 없음, 정책 없는 리소스 매니저, `PROCMGR_AID_PRIORITY` 없는 스레드, QNX 툴체인 없음, 남아 있는 레거시 네트워킹)가 더해집니다.

모든 발견에는 `파일:줄`, 해당 함수, 코드 조각, **왜 깨지는지**, **QNX 8.0에서는 무엇을 쓰는지**, 붙여 넣을 수 있는 코드 패턴, 그리고 근거 문서 URL이 함께 나옵니다.

### 분석 방식

1. **줄 번호가 유지되는 주석 제거.** 파일마다 세 가지 뷰(원본 / 주석만 지운 것 / 주석+문자열 내부까지 지운 것)를 만들고 오프셋을 공유하므로, 발견의 줄·열이 곧 열어 본 파일의 위치입니다.
2. **중괄호 매칭 함수 맵.** 발견이 어느 함수 안에 있는지, 루프 안인지까지 압니다. `main()`의 `malloc`과 1 kHz 수집 루프의 `malloc`은 같은 발견이 아닙니다.
3. **파일 종류 인식.** 빌드파일과 `.pol`에서 `#`은 주석입니다. 주석에 io-pkt가 *언급*된 것과 실제로 쓰는 것은 다릅니다.
4. **파일 간 검사.** 시작 스크립트가 `on -T sensor_t`로 띄우는 타입과 정책이 선언한 `type sensor_t;`를 비교합니다.

---

## 만들어 주는 산출물

`qnxpulse buildfile`은 `CMakeLists.txt`/`Makefile`에서 실행 파일을 추론해 다음을 씁니다.

```
qnx/images/acq_daemon.build          mkifs IFS: startup + procnto, secpolpush,
                                     slogger2, io-sock, 타입별 서비스, 라이브러리
qnx/secpol/acq_daemon.pol            서비스별 타입, allow_attach, channel connect, 능력 블록
qnx/cmake/qnx800-toolchain.cmake     qcc/q++ + -V gcc_ntoaarch64le, C++17, _QNX_SOURCE
qnx/scripts/build-image.sh           secpolcompile + mkifs 한 번에
```

빌드파일은 문서에 있는 `mkifs` 속성만 사용하고, 라이브러리는 버전 없이(`libc.so`) 적어 `+autolink`가 SONAME으로 해결하게 하며, BSP 소유인 startup 프로그램은 명시적으로 표시해 잘못된 `startup-*`를 조용히 싣는 일을 막습니다.

```text
[virtual=aarch64le,raw] startup-qemu-aarch64
[virtual=aarch64le,elf] procnto-smp

[+script] startup-script = {
    secpolpush
    on -T slogger2_t -U 20:20 slogger2
    on -T io_sock_t -u 21:21 io-sock -m phy -m socket
    waitfor /dev/socket
    on -T acq_daemon_t -u 30:30 /proc/boot/acq-daemon
    waitfor /dev/acq-daemon
    [+session] ksh -l &
}
```

`qnxpulse validate`는 `mkifs`가 못 하는 검사를 더합니다: 알 수 없는/형식이 틀린 속성, 닫히지 않은 인라인 스크립트, `secpol.bin` 없이 `secpolpush`, 타입 없이 뜨는 서비스, 선언되지 않은 타입, 절대 경로가 아닌 `allow_attach`, QNX 8.0 단종 항목, 툴체인 실수(`-lrt`, C++11, `_QNX_SOURCE` 누락, `-V` 없음).

---

## 대시보드

```sh
python3 -m qnxpulse serve --port 8787
# http://127.0.0.1:8787/          일반 모드
# http://127.0.0.1:8787/?demo=1   데모 모드: 스캔 → 생성 → 비교를 자동으로
```

| 개요 | 빌드 파이프라인 |
| --- | --- |
| ![overview](docs/screenshot-overview.png) | ![build](docs/screenshot-build.png) |

프레임워크도, CDN도, 빌드 단계도 없습니다. 오프라인에서 그대로 동작하고, 같은 엔진이 뒤에서 JSON API로 돌아갑니다.

---

## 저장소 안의 예제

| 프로젝트 | 준비도 | 무엇인가 |
| --- | ---: | --- |
| [`examples/sensor-fusion-node`](examples/sensor-fusion-node) | **100** | QNX 8.0용 1 kHz IMU 융합 노드: 채널+펄스, 절대 마감 시각, 락프리 링, `/dev/sensor/fusion` 리소스 매니저, 보안 정책, 계측 커널 |
| [`examples/legacy-linux-daemon`](examples/legacy-linux-daemon) | **31** | 같은 서비스를 리눅스 방식으로: epoll, timerfd, signalfd, eventfd, inotify, systemd, `printf`, 틱마다 `malloc` |
| [`examples/legacy-linux-daemon-qnx`](examples/legacy-linux-daemon-qnx) | **100** | 포팅 후. README에 리눅스→QNX 대응표가 있습니다 |

두 QNX 프로젝트는 실제 빌드 입력입니다: `CMakeLists.txt` + `qnx800-toolchain.cmake` + `.build` + `.pol`, 그리고 QNX 버전(SDP 8.0)·타깃(QEMU aarch64 / Raspberry Pi 5)·툴체인(`qcc -V gcc_ntoaarch64le`)이 문서화되어 있습니다.

---

## 이 저장소의 QNX 8.0 근거

* **QNX 전용 소스** — `sys/neutrino.h` 채널, `MsgSend`/`MsgReceive`, `TimerTimeout`, `ionotify`, `resmgr_attach`, `dispatch_*`, `procmgr_ability`, `ThreadCtl(_NTO_TCTL_RUNMASK_GET_AND_SET)`, `PTHREAD_PRIO_INHERIT`, `slog2`.
* **QNX 빌드 산출물** — `mkifs` IFS 빌드파일, `secpolcompile` 정책, `qcc` CMake 툴체인(`-V gcc_ntoaarch64le`, `_QNX_SOURCE`).
* **데이터로 담은 QNX 8.0 지식** — SDP 8.0 문서 페이지를 인용한 규칙 43개. `inotify_*`의 `libfsnotify.so` 이동, `itoa`/`_smalloc` 삭제, C++11/14 지원 중단, io-pkt/`devnp-*`/Qnet 단종, `procnto -P` 우선순위 경계, `/proc/boot/secpol.bin`, `secpolcompile`/`secpolpush`, `mkqnximage --type=qemu`까지 포함합니다.
* **QNX에만 쓸모 있는 출력** — 빌드파일·정책·툴체인 파일은 `mkifs`/`secpolcompile`/`qcc`의 입력입니다.

---

## 요구 사항

* Python 3.9+ (3.12에서 개발·시험). 외부 패키지 없음.
* 이미지 빌드: QNX SDP 8.0 — 비상업적 사용은 [QNX Everywhere](https://qnx.software/en/developers/get-started/qnx-everywhere)로 무료.
* 실행: QEMU(`mkqnximage --type=qemu --arch=aarch64le`) 또는 Raspberry Pi 5.

`python3 -m qnxpulse doctor`가 이 호스트에 무엇이 있는지 알려 줍니다.

---

## 테스트

```sh
python3 -m unittest discover -s tests -v
```

209개 테스트가 분석기(주석/문자열 처리, 함수 문맥, 규칙 매칭, 점수 단조성, 결정성), 생성기(빌드파일·정책·툴체인·이름 규칙·결정성), 검증기(정상/오류 사례, 파일 간 검사), 세 가지 리포트 형식, HTTP API(경로 탈출·읽기 전용 포함), CLI 전체 흐름을 덮습니다.

---

## 문서

| 문서 | 내용 |
| --- | --- |
| [codelab/README.md](codelab/README.md) | 단계별 튜토리얼: 리눅스 센서 노드를 QNX 8.0으로 옮기고 이미지까지 빌드 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 파이프라인, 모듈, 데이터 모델, 점수, 확장 방법 |
| [docs/QNX-REFERENCE.md](docs/QNX-REFERENCE.md) | 사용한 QNX 8.0 사실과 출처 URL 전체 |
| [docs/SUBMISSION.md](docs/SUBMISSION.md) | 해커톤 제출 정보, 심사 기준 대응, 재현 절차 |

## 라이선스

MIT — [LICENSE](LICENSE) 참고.

QNX, QNX OS, QNX SDP는 BlackBerry Limited의 상표입니다. 이 프로젝트는 독립적인 개발자 도구이며 BlackBerry/QNX와 제휴하거나 보증받지 않았습니다.

# megabox-open-alert

> 이 프로그램은 테스트 용도로, 실제로 실행하기 위해 만든 것이 아닙니다.

메가박스 특정 극장의 특정 날짜 예매가 열렸는지 주기적으로 확인하고, 열리면 Naver 메일로 알립니다.
GitHub Actions에서 계속 실행됩니다. 메가박스를 확인하는 부분은 국내 서버(self-hosted runner)에서 돕니다.

## 동작

- `config.py`에 적은 지역과 극장 이름으로 극장 코드를 찾고, 목표 날짜의 상영시간표 API를 확인합니다.
- 목표 날짜에 상영관 키워드와 영화 키워드가 모두 들어간 상영이 1건이라도 생기면 알림 메일을 1통 보냅니다.
- 알림을 보낸 뒤에는 workflow가 스스로 꺼집니다. 목표 날짜가 지나면 종료 안내 메일을 보내고 스스로 꺼집니다.
- 확인 주기는 `CHECK_INTERVAL_MINUTES`분이고, 매번 `JITTER_SECONDS`초 안에서 랜덤 오차를 더합니다.

## 설정 변경

`config.py`의 상수만 고치면 됩니다.

| 상수 | 뜻 |
|---|---|
| `AREA_NAME` | 메가박스 "극장" 메뉴의 지역 이름 (예: `대전/충청/세종`) |
| `THEATER_NAME` | 극장 이름 (예: `대전신세계아트앤사이언스`) |
| `TARGET_DATE` | 예매 오픈을 기다리는 날짜 (`YYYY-MM-DD`) |
| `SCREEN_KEYWORD` | 상영관 이름에 들어 있어야 하는 글자. 빈 문자열이면 모든 상영관 |
| `MOVIE_KEYWORD` | 영화 제목에 들어 있어야 하는 글자. 빈 문자열이면 모든 영화 |
| `CHECK_INTERVAL_MINUTES` | 확인 주기(분). 기본값 5, 현재 2 |
| `JITTER_SECONDS` | 랜덤 오차 범위(초). 현재 10 |
| `MAIL_TO` | 알림을 받을 주소. public 저장소라서 GitHub Secret에서 읽습니다 |

## 초기 설정

1. Naver 메일의 환경설정, POP3/IMAP 설정에서 SMTP 사용을 켭니다. 2단계 인증을 쓰면 앱 비밀번호를 발급합니다.
2. 저장소의 Settings, Secrets and variables, Actions에서 Secret 3개를 등록합니다.
   - `NAVER_USER`: Naver 아이디 (`@naver.com` 앞부분)
   - `NAVER_APP_PASSWORD`: Naver 비밀번호 또는 앱 비밀번호
   - `MAIL_TO`: 알림을 받을 메일 주소
3. 상태 보고 메일을 보내 봅니다. 프로그램이 지금 메가박스에서 받은 상영 목록과 판정이 메일로 옵니다.
   ```
   gh workflow run watch.yml -f test_mail=true
   ```
   다른 날짜의 상태도 함께 받으려면 날짜를 적습니다. 이미 열린 날짜를 넣어서 사이트 화면과 비교해 볼 수 있습니다.
   ```
   gh workflow run watch.yml -f test_mail=true -f report_dates=2026-12-20,2026-12-22
   ```
4. 감시를 시작합니다. 직접 시작하지 않아도 30분 안에 schedule이 시작합니다.
   ```
   gh workflow run watch.yml
   ```

Secret이 등록되지 않은 동안에는 감시를 시작하지 않고 경고만 남깁니다.

## 실행 구조

- GitHub Actions의 cron은 최소 5분 간격이고 자주 밀려서, cron으로 매번 확인하지 않습니다.
- `watch` job 1개가 약 5시간 30분 동안 loop를 돌면서 직접 대기 시간을 조절합니다.
- job이 끝날 때 다음 실행을 스스로 시작합니다. 교대할 때 1분 안팎의 공백이 생길 수 있습니다.
- `watchdog` workflow가 5분마다 감시 실행이 살아 있는지 확인하고, 2번 연속으로 없으면 감시를 다시 시작합니다. `watchdog`도 같은 방식으로 약 5시간 30분씩 돌면서 스스로 교대합니다.
- `watch`는 시작할 때마다 `watchdog`이 돌고 있는지 확인하고, 없으면 시작합니다. 둘이 서로를 살리는 구조입니다.
- schedule도 걸어 두었지만 GitHub가 실행하지 않는 경우가 있어서 복구를 schedule에 맡기지 않습니다. 이미 실행 중이면 `guard` job에서 바로 끝납니다.

## 국내 서버에서 실행

메가박스는 해외 IP의 접속을 막을 때가 있습니다. (2026-12-11에 확인) 그래서 메가박스를 확인하는 `watch` job은 국내 서버에서 돌립니다.

1. 국내 리전의 Linux 서버를 만들고, 서버에서 `curl -s -o /dev/null -m 15 -A "Mozilla/5.0" -w "%{http_code}\n" https://www.megabox.co.kr/theater/list`가 `200`을 출력하는지 확인합니다. 메가박스는 `curl`의 기본 User-Agent로 온 요청을 끊기 때문에 `-A` 옵션이 꼭 필요합니다.
2. 저장소의 Settings, Actions, Runners에서 New self-hosted runner를 누르고, 화면에 나오는 명령을 서버에서 실행합니다. 마지막에 `./run.sh` 대신 `sudo ./svc.sh install`, `sudo ./svc.sh start`를 실행하면 서버가 다시 켜져도 runner가 자동으로 뜹니다.
3. 저장소 변수를 등록합니다: `gh variable set WATCH_RUNNER --body self-hosted`
4. 저장소가 public이면 Settings, Actions, General의 Approval for running fork pull request workflows를 Require approval for all external contributors로 바꿉니다. 다른 사람의 pull request가 서버에서 실행되는 것을 막기 위해서입니다.

`WATCH_RUNNER` 변수를 지우면 `watch` job은 다시 GitHub의 runner에서 돕니다. `guard`와 `watchdog`은 항상 GitHub의 runner에서 돕니다. 서버가 꺼져서 감시 job이 10분 넘게 서버를 기다리기만 하면 `watchdog`이 메일로 알립니다.

서버에는 `python3`(3.8 이상)만 있으면 되고, Naver 비밀번호를 서버에 저장하지 않습니다.

## 중단, 재실행

- 중단: `gh workflow disable watch.yml`을 실행하고, 진행 중인 `watch` 실행은 Actions 탭에서 취소합니다. `watchdog`은 감시 workflow가 꺼진 것을 보고 5분 안에 스스로 멈춥니다.
- 재실행: `config.py`의 상수를 고쳐서 push하고 `gh workflow enable watch.yml`, `gh workflow run watch.yml`을 차례로 실행합니다. `watchdog`은 `watch`가 시작하면서 다시 켭니다.

## 로컬 테스트

패키지를 설치할 필요가 없습니다. (Python 3.8 이상, 표준 라이브러리만 사용)

```
python3 main.py --once                     # 1번만 확인하고 결과를 출력합니다. 메일은 보내지 않습니다.
python3 main.py --once --date 2026-12-20   # 날짜만 바꿔서 확인합니다.
python3 -m unittest discover -s tests      # 단위 테스트
```

## 접속 점검

`probe` workflow는 runner에서 메가박스에 접속되는지 단계별(DNS, TCP 연결, 첫 화면, 극장 목록, API)로 확인합니다.
감시가 계속 실패하면 먼저 확인해 보세요.

```
gh workflow run probe.yml                    # GitHub의 runner(해외 IP)에서 확인합니다.
gh workflow run probe.yml -f runner=server   # 등록한 국내 서버에서 확인합니다.
```

# megabox-open-alert

메가박스 특정 극장의 특정 날짜 예매가 열렸는지 주기적으로 확인하고, 열리면 Naver 메일로 알립니다.
GitHub Actions에서 계속 실행됩니다.

## 동작

- `config.py`에 적은 지역과 극장 이름으로 극장 코드를 찾고, 목표 날짜의 상영시간표 API를 확인합니다.
- 목표 날짜에 상영관 키워드와 영화 키워드가 모두 들어간 상영이 1건이라도 생기면 알림 메일을 1통 보냅니다.
- 알림을 보낸 뒤에는 workflow가 스스로 꺼집니다. 목표 날짜가 지나면 종료 안내 메일을 보내고 스스로 꺼집니다.
- 확인 주기는 `CHECK_INTERVAL_MINUTES`분이고, 매번 `JITTER_SECONDS`초 안에서 랜덤 오차를 더합니다. (2분에 오차 10초면 110초에서 130초 사이)

### 놓치지 않기 위한 장치

- 확인하다가 어떤 오류가 나도 감시는 죽지 않고 다음 주기에 다시 시도합니다. `MAX_CONSECUTIVE_FAILURES`번 연속으로 실패하면 오류 메일을 1통 보냅니다.
- 1시간마다 내일 날짜를 조회해서 API가 정상인지 점검합니다. 상영이 1건도 없으면 "아직 열리지 않음"이 아니라 API 이상으로 보고, 연속으로 반복되면 오류 메일을 보냅니다.
- 1시간마다 메일 로그인을 확인합니다. 로그인이 계속 거부되면 알림을 보낼 수 없으므로 실행을 실패로 끝내서 Actions 화면에 드러나게 합니다.
- 키워드는 띄어쓰기, 대소문자, 기호를 무시하고 비교합니다. `듄: 파트 3`, `듄:파트3`, `듄 파트 3`이 모두 같습니다.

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
- 30분마다 도는 schedule은 감시가 죽었을 때 다시 살리는 안전장치입니다. 이미 감시 중이면 `guard` job에서 바로 끝납니다.

## 중단, 재실행

- 중단: `gh workflow disable watch.yml`을 실행하고, 진행 중인 실행은 Actions 탭에서 취소합니다.
- 재실행: `config.py`의 상수를 고쳐서 push하고 `gh workflow enable watch.yml`, `gh workflow run watch.yml`을 차례로 실행합니다.

## 로컬 테스트

패키지를 설치할 필요가 없습니다. (Python 3.9 이상, 표준 라이브러리만 사용)

```
python3 main.py --once                     # 1번만 확인하고 결과를 출력합니다. 메일은 보내지 않습니다.
python3 main.py --once --date 2026-12-20   # 날짜만 바꿔서 확인합니다.
python3 -m unittest discover -s tests      # 단위 테스트
```

## 접속 점검

`probe` workflow는 GitHub Actions runner(해외 IP)에서 메가박스에 접속되는지 확인합니다.
감시가 계속 실패하면 `gh workflow run probe.yml`로 먼저 확인해 보세요.

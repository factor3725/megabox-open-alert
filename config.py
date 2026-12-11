"""설정 상수를 모아 둔 파일입니다. 다른 극장이나 날짜에 다시 쓸 때는 이 파일만 고치면 됩니다."""

import os

# ---------------------------------------------------------------------------
# 감시 대상
# ---------------------------------------------------------------------------
# 메가박스 사이트의 "극장" 메뉴에 보이는 지역 이름과 극장 이름을 그대로 적습니다.
AREA_NAME = "대전/충청/세종"
THEATER_NAME = "대전신세계아트앤사이언스"

# 예매 오픈을 기다리는 날짜입니다. (YYYY-MM-DD)
TARGET_DATE = "2026-12-22"

# 상영관 이름과 영화 제목에 들어 있어야 하는 글자입니다.
# 띄어쓰기와 대소문자는 무시하고 비교합니다. 빈 문자열("")이면 그 조건은 검사하지 않습니다.
SCREEN_KEYWORD = "DOLBY CINEMA"
MOVIE_KEYWORD = "듄: 파트 3"

# ---------------------------------------------------------------------------
# 확인 주기
# ---------------------------------------------------------------------------
DEFAULT_CHECK_INTERVAL_MINUTES = 5

# 확인 주기(분)입니다. 기본값은 5분이고 지금은 2분으로 둡니다.
CHECK_INTERVAL_MINUTES = 2

# 매번 주기에 더하는 랜덤 오차의 범위(초)입니다. 10이면 -10초에서 +10초 사이입니다.
JITTER_SECONDS = 10

# ---------------------------------------------------------------------------
# 메일
# ---------------------------------------------------------------------------
# 알림을 받을 메일 주소입니다.
# 이 저장소는 public이라서 주소를 코드에 적지 않고 GitHub Secret(MAIL_TO)에서 읽습니다.
MAIL_TO = os.environ.get("MAIL_TO", "")

# 메일을 보내는 Naver 계정입니다. 이것도 GitHub Secrets에서 읽습니다.
NAVER_USER = os.environ.get("NAVER_USER", "")
NAVER_APP_PASSWORD = os.environ.get("NAVER_APP_PASSWORD", "")

SMTP_HOST = "smtp.naver.com"
SMTP_PORT = 465
MAIL_RETRY_COUNT = 3
MAIL_RETRY_DELAY_SECONDS = 5

# ---------------------------------------------------------------------------
# 실행
# ---------------------------------------------------------------------------
# job 1회가 감시 loop를 도는 시간(분)입니다. GitHub Actions의 job 제한 시간이 6시간이라서
# 그보다 짧게 잡고, 끝나면 다음 실행이 이어받습니다.
RUN_DURATION_MINUTES = 330

# 이 횟수만큼 연속으로 확인에 실패하면 오류 메일을 1통 보냅니다.
MAX_CONSECUTIVE_FAILURES = 5

# 메가박스 요청 1건의 제한 시간(초)입니다.
REQUEST_TIMEOUT_SECONDS = 15

# API가 정상인지 점검하는 주기(분)입니다. 내일 날짜를 조회해서 상영이 1건도 없으면
# "아직 열리지 않음"이 아니라 API 이상으로 봅니다.
API_CHECK_INTERVAL_MINUTES = 60

# API 점검이 이 횟수만큼 연속으로 실패하면 오류 메일을 1통 보냅니다.
API_CHECK_FAILURE_LIMIT = 3

# 감시 중에 메일 로그인이 계속 되는지 확인하는 주기(분)입니다.
MAIL_CHECK_INTERVAL_MINUTES = 60

# 메일 로그인이 이 횟수만큼 연속으로 거부되면 알림을 보낼 수 없다고 보고 실행을 실패로 끝냅니다.
MAIL_REJECTION_LIMIT = 2

# ---------------------------------------------------------------------------
# 감시를 지켜보는 watchdog
# ---------------------------------------------------------------------------
# watchdog이 지켜보는 감시 workflow의 파일 이름입니다.
WATCH_WORKFLOW_FILE = "watch.yml"

# 감시 workflow 안에서 실제로 감시 loop를 도는 job의 이름입니다.
WATCH_JOB_NAME = "watch"

# 감시 실행이 이 횟수만큼 연속으로 서버(runner)를 기다리기만 하면,
# 서버가 꺼진 것으로 보고 메일을 1통 보냅니다.
WATCHDOG_WAITING_POLLS_BEFORE_MAIL = 2

# watchdog이 감시 실행이 살아 있는지 확인하는 주기(분)입니다.
WATCHDOG_POLL_MINUTES = 5

# 이 횟수만큼 연속으로 감시 실행이 없으면 감시를 다시 시작합니다.
WATCHDOG_MISSES_BEFORE_RESTART = 2

# 감시를 다시 시작한 뒤 이 시간(분) 동안은 또 시작하지 않습니다.
# 메일 설정 문제처럼 시작하자마자 실패하는 경우에 실행이 계속 쌓이는 것을 막습니다.
WATCHDOG_RESTART_COOLDOWN_MINUTES = 30

# ---------------------------------------------------------------------------
# 메가박스 사이트
# ---------------------------------------------------------------------------
BASE_URL = "https://www.megabox.co.kr"
THEATER_LIST_URL = BASE_URL + "/theater/list"
SCHEDULE_API_URL = BASE_URL + "/on/oh/ohc/Brch/schedulePage.do"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

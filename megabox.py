"""메가박스 사이트에서 극장 코드와 상영시간표를 읽습니다."""

import html
import http.client
import json
import re
import unicodedata
import urllib.request

import config


class MegaboxError(Exception):
    """메가박스 접속이 실패했거나 응답이 예상한 형태가 아닐 때 냅니다."""


def _request(url, *, data=None, headers=None):
    request_headers = {
        "User-Agent": config.USER_AGENT,
        "Accept-Language": "ko-KR,ko;q=0.9",
    }
    request_headers.update(headers or {})
    request = urllib.request.Request(url, data=data, headers=request_headers)
    try:
        with urllib.request.urlopen(request, timeout=config.REQUEST_TIMEOUT_SECONDS) as response:
            return response.read().decode("utf-8", errors="replace")
    except (OSError, http.client.HTTPException) as error:
        # URLError, HTTPError, timeout은 OSError이고,
        # 응답이 중간에 끊기는 IncompleteRead 등은 HTTPException입니다.
        raise MegaboxError(f"{url} 요청에 실패했습니다: {type(error).__name__}: {error}") from error


def normalize(text):
    """비교할 수 있도록 글자와 숫자만 남기고 소문자로 바꿉니다.

    HTML entity를 풀고, 전각 문자를 반각으로 바꾸고, 공백과 기호를 모두 없앱니다.
    "듄: 파트 3", "듄:파트3", "듄 파트 3", "듄：파트 3"이 모두 같은 값이 됩니다.
    """
    text = unicodedata.normalize("NFKC", html.unescape(str(text or "")))
    return re.sub(r"[\W_]+", "", text).casefold()


def clean(text):
    """화면에 보여 줄 수 있도록 HTML entity만 풉니다."""
    return html.unescape(str(text or "")).strip()


def parse_branch_no(list_html, area_name, theater_name):
    """극장 목록 HTML에서 지역과 극장 이름으로 극장 코드(brchNo)를 찾습니다."""
    sections = list_html.split('class="sel-city">')[1:]
    if not sections:
        raise MegaboxError("극장 목록 페이지에서 지역 목록을 찾지 못했습니다. 페이지 구조가 바뀐 것 같습니다.")

    areas = []
    for section in sections:
        section_area = clean(section.split("<", 1)[0])
        areas.append(section_area)
        if normalize(section_area) != normalize(area_name):
            continue
        theaters = re.findall(r'href="/theater\?brchNo=(\d+)"[^>]*>([^<]+)</a>', section)
        for branch_no, name in theaters:
            if normalize(name) == normalize(theater_name):
                return branch_no
        names = ", ".join(clean(name) for _, name in theaters)
        raise MegaboxError(f"'{area_name}' 지역에 '{theater_name}' 극장이 없습니다. 이 지역의 극장: {names}")

    raise MegaboxError(f"'{area_name}' 지역을 찾지 못했습니다. 사이트의 지역: {', '.join(areas)}")


def resolve_branch_no(area_name, theater_name):
    return parse_branch_no(_request(config.THEATER_LIST_URL), area_name, theater_name)


def parse_schedule(body):
    """상영시간표 API 응답에서 상영 목록을 꺼냅니다. 형태가 다르면 예외를 냅니다."""
    try:
        payload = json.loads(body)
    except ValueError as error:
        raise MegaboxError(f"상영시간표 응답이 JSON이 아닙니다: {body[:200]!r}") from error

    if not isinstance(payload, dict) or payload.get("statCd") != 0:
        raise MegaboxError(f"상영시간표 응답의 상태가 정상이 아닙니다: {body[:200]!r}")

    mega_map = payload.get("megaMap")
    showings = mega_map.get("movieFormList") if isinstance(mega_map, dict) else None
    if not isinstance(showings, list):
        raise MegaboxError("상영시간표 응답에 movieFormList가 없습니다. API 구조가 바뀐 것 같습니다.")
    return showings


def fetch_schedule(branch_no, play_date):
    """극장 코드와 날짜(YYYYMMDD)로 그날의 상영 목록을 받습니다. 열리지 않은 날짜는 빈 목록입니다."""
    body = json.dumps({
        "masterType": "brch",
        "detailType": "area",
        "brchNo": branch_no,
        "brchNo1": branch_no,
        "firstAt": "N",
        "playDe": play_date,
    }).encode("utf-8")
    response = _request(
        config.SCHEDULE_API_URL,
        data=body,
        headers={
            "Content-Type": "application/json; charset=UTF-8",
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "X-Requested-With": "XMLHttpRequest",
            "Origin": config.BASE_URL,
            "Referer": f"{config.BASE_URL}/theater?brchNo={branch_no}",
        },
    )
    return parse_schedule(response)


def find_open_showings(showings, play_date, screen_keyword, movie_keyword):
    """목표 날짜의 상영 중에서 상영관과 영화 키워드가 모두 들어 있는 것만 남깁니다."""
    screen_key = normalize(screen_keyword)
    movie_key = normalize(movie_keyword)
    matched = []
    for showing in showings:
        if not isinstance(showing, dict) or showing.get("playDe") != play_date:
            continue
        if screen_key and screen_key not in normalize(showing.get("theabExpoNm")):
            continue
        if movie_key and movie_key not in normalize(showing.get("movieNm")):
            continue
        matched.append(showing)
    return sort_showings(matched)


def sort_showings(showings):
    """시작 시각, 상영관 이름 순서로 정렬합니다."""
    return sorted(
        (showing for showing in showings if isinstance(showing, dict)),
        key=lambda showing: (str(showing.get("playStartTime") or ""), clean(showing.get("theabExpoNm"))),
    )


def describe(showing):
    """상영 1건을 사람이 읽을 수 있는 1줄로 만듭니다."""
    bookable = showing.get("bokdAbleAt")
    return "{start} {movie} / {screen} ({kind}) 남은 좌석 {rest}/{total}, 예매 {bookable}".format(
        start=showing.get("playStartTime", "?"),
        movie=clean(showing.get("movieNm")),
        screen=clean(showing.get("theabExpoNm")),
        kind=clean(showing.get("playKindNm")),
        rest=showing.get("restSeatCnt", "?"),
        total=showing.get("totSeatCnt", "?"),
        bookable="가능" if bookable == "Y" else f"불가 표시({bookable})",
    )

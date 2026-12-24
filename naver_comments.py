"""네이버 블로그 댓글 수집기: 글 링크만 넣으면 댓글·답글을 CSV(엑셀용)로 저장합니다.

사용법:
  python naver_comments.py                       (실행 후 링크 붙여넣기)
  python naver_comments.py "https://blog.naver.com/아이디/글번호"
설치할 패키지는 없습니다. (파이썬 3.8 이상)
"""
import csv
import html
import json
import re
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

API = "https://apis.naver.com/commentBox/cbox/web_naver_list_json.json"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
PAGE_SIZE = 100
DELAY = 0.5  # 페이지 사이 쉬는 시간(초). 서버에 부담을 주지 않도록 줄이지 마세요.
COLUMNS = ["번호", "구분", "원댓글번호", "작성자", "블로그ID", "내용", "작성시각", "공감수", "스티커/사진"]


class ScrapeError(Exception):
    """사용자에게 그대로 보여 줄 오류."""


def fetch(url, referer="https://m.blog.naver.com/"):
    """(최종 주소, 본문)을 돌려줍니다. 일시적인 오류는 3번까지 시도합니다."""
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers={"User-Agent": UA, "Referer": referer}), timeout=15) as r:
                return r.geturl(), r.read().decode("utf-8", "replace")
        except HTTPError as e:
            if e.code < 500 and e.code != 429:
                raise ScrapeError(f"페이지를 열 수 없습니다 (HTTP {e.code}). 링크를 확인하세요.")
            error = e
        except (URLError, OSError) as e:
            error = e
        if attempt < 2:
            time.sleep(2 * (attempt + 1))
    raise ScrapeError(f"네이버에 연결하지 못했습니다: {error}")


def parse_link(link):
    """링크에서 (블로그ID, 글번호)를 찾습니다. 못 찾으면 None."""
    u = urlparse(link)
    if u.hostname not in ("blog.naver.com", "m.blog.naver.com"):
        return None
    q = parse_qs(u.query)
    parts = [p for p in u.path.split("/") if p]
    log_no = q.get("logNo", [None])[0]
    blog_id = q.get("blogId", [None])[0]
    if not blog_id and parts and "." not in parts[0]:
        blog_id = parts[0]
    if not log_no and len(parts) >= 2 and parts[1].isdigit():
        log_no = parts[1]
    if blog_id and log_no and re.fullmatch(r"[\w-]+", blog_id) and re.fullmatch(r"[0-9]+", log_no):
        return blog_id, log_no
    return None


def resolve_link(text):
    # 앱의 '공유하기'로 복사하면 제목과 링크가 함께 붙으므로 링크만 뽑습니다.
    m = re.search(r"(?:https?://)?(?:m\.)?(?:blog\.naver\.com|naver\.me)/[^\s\"'<>]+", text)
    if not m:
        raise ScrapeError("네이버 블로그 링크가 아닙니다.")
    link = m.group(0)
    if not link.startswith("http"):
        link = "https://" + link
    found = parse_link(link)
    if not found and urlparse(link).hostname == "naver.me":  # 짧은 주소
        found = parse_link(fetch(link)[0])
    if not found:
        raise ScrapeError("글 번호를 찾지 못했습니다. 블로그 메인이 아니라 '글' 링크를 넣어 주세요.")
    return found


def get_post(blog_id, log_no):
    """댓글 API에 필요한 블로그 고유번호와 글 제목을 찾습니다."""
    _, page = fetch(f"https://blog.naver.com/PostView.naver?blogId={blog_id}&logNo={log_no}")
    no = re.search(r"var blogNo = '(\d+)'", page)
    if not no:
        raise ScrapeError("글을 열 수 없습니다. 삭제되었거나 비공개·이웃공개 글일 수 있습니다.")
    title = re.search(r'<meta property="og:title" content="([^"]*)"', page)
    return no.group(1), html.unescape(title.group(1)) if title else ""


def get_comments(blog_id, log_no, blog_no):
    """(댓글 목록, 네이버가 알려준 전체 줄 수)를 돌려줍니다."""
    seen, page, total_pages, total_rows = {}, 1, 1, 0
    while page <= total_pages:
        query = urlencode({
            "ticket": "blog", "templateId": "default", "pool": "blogid", "lang": "ko", "country": "KR",
            "objectId": f"{blog_no}_201_{log_no}", "groupId": blog_no, "listType": "OBJECT",
            "pageType": "default", "page": page, "pageSize": PAGE_SIZE, "indexSize": 10,
            "replyPageSize": 10, "showReply": "true",
        })
        _, body = fetch(f"{API}?{query}", referer=f"https://m.blog.naver.com/{blog_id}/{log_no}")
        try:
            data = json.loads(body)
        except ValueError:
            raise ScrapeError("댓글 응답을 읽을 수 없습니다. 네이버 쪽 구조가 바뀌었을 수 있습니다.")
        if not data.get("success"):
            raise ScrapeError(f"댓글을 가져오지 못했습니다: {data.get('message')} ({data.get('code')})")
        result = data["result"]
        model = result.get("pageModel") or {}
        total_pages, total_rows = model.get("totalPages", 0), model.get("totalRows", 0)
        for c in result.get("commentList") or []:
            seen.setdefault(c["commentNo"], c)  # 수집 중 새 댓글이 달려 밀려도 중복 저장하지 않음
        print(f"  {page}/{max(total_pages, 1)} 페이지 · 누적 {len(seen)}개")
        page += 1
        if page <= total_pages:
            time.sleep(DELAY)
    return list(seen.values()), total_rows


def clean(text):
    text = re.sub(r"<br\s*/?>", "\n", text or "", flags=re.I)
    return html.unescape(re.sub(r"</?[a-zA-Z][^>]*>", "", text)).strip()


def for_excel(text):
    # '=', '-_-' 처럼 시작하는 글을 엑셀이 수식으로 읽어 깨뜨리거나 실행하는 것을 막습니다.
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def to_rows(comments):
    """원댓글 바로 아래에 그 답글이 오도록 시간순으로 정리합니다."""
    when = {c["commentNo"]: c.get("sortValue") or 0 for c in comments}

    def is_reply(c):
        return c["parentCommentNo"] != c["commentNo"]

    comments = sorted(comments, key=lambda c: (
        when.get(c["parentCommentNo"], when[c["commentNo"]]), c["parentCommentNo"],
        is_reply(c), when[c["commentNo"]]))
    number = {c["commentNo"]: i for i, c in enumerate(comments, 1)}
    rows = []
    for c in comments:
        content = clean(c.get("contents"))
        if c.get("deleted"):
            content = "(삭제된 댓글)"
        elif c.get("secret") and not content:
            content = "(비밀 댓글)"
        elif c.get("blind") and not content:
            content = "(가려진 댓글)"
        extra = [x for x in ("스티커" if c.get("stickerId") else "", "사진" if c.get("imageCount") else "") if x]
        rows.append([
            number[c["commentNo"]], "답글" if is_reply(c) else "댓글",
            number.get(c["parentCommentNo"], "") if is_reply(c) else "",
            for_excel(clean(c.get("userName"))), for_excel(c.get("profileUserId") or ""), for_excel(content),
            (c.get("regTime") or "")[:19].replace("T", " "), c.get("sympathyCount") or 0, "+".join(extra),
        ])
    return rows


def save(rows, blog_id, log_no):
    folder = Path(__file__).resolve().parent
    stem = f"댓글_{blog_id}_{log_no}"
    for name in (folder / f"{stem}.csv", folder / f"{stem}_{time.strftime('%H%M%S')}.csv"):
        try:
            with open(name, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig: 엑셀 한글 깨짐 방지
                csv.writer(f).writerows([COLUMNS, *rows])
            return name
        except PermissionError:  # 같은 파일을 엑셀로 열어 둔 경우 새 이름으로 저장
            continue
    raise ScrapeError("파일을 저장하지 못했습니다. 폴더 권한을 확인하세요.")


def scrape(text):
    blog_id, log_no = resolve_link(text)
    blog_no, title = get_post(blog_id, log_no)
    print(f"글 제목: {title}")
    comments, total = get_comments(blog_id, log_no, blog_no)
    if not comments:
        print("댓글이 없습니다. (댓글을 막아 둔 글일 수도 있습니다)")
        return
    rows = to_rows(comments)
    path = save(rows, blog_id, log_no)
    replies = sum(r[1] == "답글" for r in rows)
    print(f"완료: 댓글 {len(rows) - replies}개 + 답글 {replies}개 → {path}")
    if len(rows) < total:
        print(f"주의: 네이버 기준 {total}개 중 {len(rows)}개만 받았습니다. 잠시 뒤 다시 실행해 보세요.")


def main():
    if sys.argv[1:]:
        try:
            scrape(" ".join(sys.argv[1:]))
        except ScrapeError as e:
            sys.exit(f"오류: {e}")
        return
    while True:  # 더블클릭 실행: 창이 바로 닫히지 않도록 계속 입력을 받음
        try:
            text = input("\n네이버 블로그 글 링크 (끝내려면 그냥 Enter): ").strip()
        except EOFError:
            return
        if not text:
            return
        try:
            scrape(text)
        except ScrapeError as e:
            print(f"오류: {e}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n중단했습니다.")

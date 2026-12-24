"""네이버 블로그 댓글 수집기: 글 링크만 넣으면 댓글·답글·스티커·사진을 저장합니다.

결과: CSV(엑셀용), 이미지 폴더, 그림까지 한눈에 보는 HTML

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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlencode, urlparse
from urllib.request import Request, urlopen

API = "https://apis.naver.com/commentBox/cbox/web_naver_list_json.json"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
PAGE_SIZE = 100
DELAY = 0.5  # 페이지 사이 쉬는 시간(초). 서버에 부담을 주지 않도록 줄이지 마세요.
COLUMNS = ["번호", "구분", "원댓글번호", "작성자", "블로그ID", "내용", "작성시각", "공감수", "스티커/사진", "이미지파일"]
IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif", "image/webp": ".webp"}


class ScrapeError(Exception):
    """사용자에게 그대로 보여 줄 오류."""


def fetch_raw(url, referer="https://m.blog.naver.com/"):
    """(최종 주소, 파일 종류, 내용)을 돌려줍니다. 일시적인 오류는 3번까지 시도합니다."""
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers={"User-Agent": UA, "Referer": referer}), timeout=15) as r:
                return r.geturl(), r.headers.get_content_type(), r.read()
        except HTTPError as e:
            if e.code < 500 and e.code != 429:
                raise ScrapeError(f"페이지를 열 수 없습니다 (HTTP {e.code}). 링크를 확인하세요.")
            error = e
        except (URLError, OSError) as e:
            error = e
        if attempt < 2:
            time.sleep(2 * (attempt + 1))
    raise ScrapeError(f"네이버에 연결하지 못했습니다: {error}")


def fetch(url, **kw):
    final_url, _, body = fetch_raw(url, **kw)
    return final_url, body.decode("utf-8", "replace")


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


def image_sources(c):
    """댓글 하나에 달린 이미지들의 (파일 이름, 주소) 목록."""
    if c.get("deleted"):
        return []
    found = []
    sticker = re.fullmatch(r"(\w+)-(\d+)", c.get("stickerId") or "")
    if sticker:
        group, index = sticker.groups()
        moving = (c.get("sticker") or {}).get("animation")
        kind = "gif?type=pa50_50" if moving else "png?type=p100_100"  # 움직이는 스티커는 GIF로만 제공됨
        found.append((f"스티커_{group}-{index}",
                      f"https://storep-phinf.pstatic.net/{group}/original_{index}.{kind}"))
    for i, image in enumerate(c.get("imageList") or [], 1):
        url = image.get("url") or ""
        if (urlparse(url).hostname or "").endswith(".pstatic.net"):  # 네이버 이미지 서버만
            found.append((f"사진_{c['commentNo']}_{i}", url))
    return found


def download_images(comments, folder):
    """이미지를 folder에 받고 {파일 이름(확장자 제외): 저장된 파일 이름}을 돌려줍니다."""
    sources = dict(x for c in comments for x in image_sources(c))  # 같은 스티커는 한 번만
    if not sources:
        return {}
    folder.mkdir(exist_ok=True)
    have = {f.stem: f.name for f in folder.iterdir() if f.suffix in IMAGE_TYPES.values()}

    def get(item):
        stem, url = item
        if stem in have:  # 다시 실행할 때는 받은 파일을 재사용
            return stem, have[stem]
        try:
            _, kind, body = fetch_raw(url)
        except ScrapeError:
            return stem, None
        if kind not in IMAGE_TYPES or not body:
            return stem, None
        temp = folder / f"{stem}.part"  # 도중에 끊겨도 깨진 이미지가 남지 않도록
        temp.write_bytes(body)
        temp.replace(folder / (stem + IMAGE_TYPES[kind]))
        return stem, stem + IMAGE_TYPES[kind]

    print(f"  이미지 {len(sources)}개 받는 중...")
    with ThreadPoolExecutor(4) as pool:
        files = {stem: name for stem, name in pool.map(get, sources.items()) if name}
    if len(files) < len(sources):
        print(f"주의: 이미지 {len(sources) - len(files)}개는 받지 못했습니다. 다시 실행하면 빠진 것만 받습니다.")
    return files


def to_rows(comments, files):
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
            "\n".join(files[stem] for stem, _ in image_sources(c) if stem in files),
        ])
    return rows


def save_csv(rows, base):
    for path in (base.with_name(base.name + ".csv"), base.with_name(f"{base.name}_{time.strftime('%H%M%S')}.csv")):
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig: 엑셀 한글 깨짐 방지
                csv.writer(f).writerows([COLUMNS, *rows])
            return path
        except PermissionError:  # 같은 파일을 엑셀로 열어 둔 경우 새 이름으로 저장
            continue
    raise ScrapeError("파일을 저장하지 못했습니다. 폴더 권한을 확인하세요.")


def save_html(rows, base, title, link, image_folder):
    """댓글과 그림을 함께 보는 페이지. 이미지 폴더와 같은 위치에 있어야 그림이 보입니다."""
    e = html.escape
    items = []
    for number, kind, _, name, _, content, when, likes, _, images in rows:
        pictures = "".join(f'<img loading="lazy" alt="" src="{quote(f"{image_folder.name}/{f}")}">'
                           for f in images.split("\n") if f)
        items.append(f'<li class="{"reply" if kind == "답글" else ""}"><small>{number} · <b>{e(name)}</b> · '
                     f'{e(when)} · 공감 {likes}</small><p>{e(content)}</p>{pictures}</li>')
    path = base.with_name(base.name + ".html")
    path.write_text(f"""<!DOCTYPE html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width"><title>{e(title)} 댓글</title>
<style>body{{max-width:720px;margin:24px auto;padding:0 16px;font-family:'Malgun Gothic',sans-serif;line-height:1.6}}
ul{{list-style:none;padding:0}}li{{padding:12px 0;border-top:1px solid #ddd}}.reply{{margin-left:32px}}
small{{color:#666}}p{{margin:4px 0;white-space:pre-wrap;overflow-wrap:anywhere}}
img{{max-width:min(100%,320px);max-height:400px;margin-right:8px}}</style>
<h1><a href="{e(link)}">{e(title)}</a></h1><ul>
{chr(10).join(items)}
</ul></html>""", encoding="utf-8")
    return path


def scrape(text):
    blog_id, log_no = resolve_link(text)
    blog_no, title = get_post(blog_id, log_no)
    print(f"글 제목: {title}")
    comments, total = get_comments(blog_id, log_no, blog_no)
    if not comments:
        print("댓글이 없습니다. (댓글을 막아 둔 글일 수도 있습니다)")
        return
    base = Path(__file__).resolve().parent / f"댓글_{blog_id}_{log_no}"
    image_folder = base.with_name(base.name + "_이미지")
    try:
        files = download_images(comments, image_folder)
        rows = to_rows(comments, files)
        csv_path = save_csv(rows, base)
        html_path = save_html(rows, base, title, f"https://blog.naver.com/{blog_id}/{log_no}", image_folder)
    except OSError as e:
        raise ScrapeError(f"파일을 저장하지 못했습니다: {e}")
    replies = sum(r[1] == "답글" for r in rows)
    print(f"완료: 댓글 {len(rows) - replies}개 + 답글 {replies}개, 이미지 파일 {len(files)}개")
    print(f"  엑셀용: {csv_path}\n  그림과 함께 보기: {html_path}")
    if files:
        print(f"  이미지 폴더: {image_folder}")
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

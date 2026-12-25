"""
두각학원 좌석신청 도우미 (www.dugak.net/mypage/seat.do)

더블클릭 → 1(연습: 마지막 확인창에서 '취소') 또는 2(실전) → 열린 브라우저에서 '학생 ID'로 직접 로그인
→ 강의 번호와 원하는 자리 선택 → 신청 시작 시각까지 기다렸다가 앞자리부터 신청.

- 아이디/비밀번호는 묻지도 저장하지도 않습니다 (로그인은 브라우저에서 직접).
- 좌석은 1개만 신청합니다. 이미 신청한 좌석을 취소하거나 바꾸지 않습니다.
- clicker.py와 같은 폴더에 있어야 합니다. 멈추려면 검은 창에서 Ctrl+C.
"""

import os
import re
import time
from datetime import datetime, timedelta, timezone

import clicker  # 브라우저 찾기, 서버 시계 맞추기 (playwright 자동 설치 포함)
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get("DUGAK_BASE", "https://www.dugak.net")
LIST_URL = BASE + "/mypage/seat.do"
DIAG_FILE = os.path.join(HERE, "두각진단.txt")
KST = timezone(timedelta(hours=9))
MIN_GAP = 1.0        # 새로고침/신청 사이 최소 간격(초): 서버에 부담을 주지 않도록
RETRY_SECONDS = 60   # 시작 시각이 지나도 안 열리면 이만큼까지만 다시 확인
MAX_TRIES = 10       # 다른 사람이 먼저 잡았을 때 다음 자리로 넘어가는 최대 횟수

# 강의 카드 찾기: '신청기간' 글자에서 위로 올라가며 강의 제목까지 들어 있는 가장 작은 상자를 찾는다
JS_CARDS = r"""() => {
  document.querySelectorAll('[data-dg-card]').forEach(e => e.removeAttribute('data-dg-card'));
  const out = [];
  for (const el of document.querySelectorAll('body *')) {
    if (el.children.length || !/^신청\s*기간/.test(el.textContent.trim()) || !el.getClientRects().length) continue;
    let box = el;
    while (box && box !== document.body) {
      const t = box.innerText, i = t.indexOf('강의일');
      if (i > 0 && t.slice(0, i).trim()) break;
      box = box.parentElement;
    }
    if (!box || box === document.body || box.hasAttribute('data-dg-card')) continue;
    box.setAttribute('data-dg-card', out.length);
    out.push(box.innerText);
  }
  return out;
}"""

# 좌석 찾기: 이름, 화면 위치, 신청 가능 여부
JS_SEATS = r"""() => {
  const re = /[A-Z]+-\d+-\d+/;
  let els = [...document.querySelectorAll('.seat')].filter(e => re.test(e.dataset.name || e.textContent));
  if (!els.length)
    els = [...document.querySelectorAll('body *')].filter(
      e => !e.children.length && /^[A-Z]+-\d+-\d+$/.test(e.textContent.trim()));
  const out = [];
  for (const e of els) {
    const r = e.getBoundingClientRect();
    if (!r.width) continue;
    const c = (getComputedStyle(e).backgroundColor.match(/[\d.]+/g) || []).map(Number);
    const dark = c.length >= 3 && (c.length < 4 || c[3] > 0.5) && (c[0] + c[1] + c[2]) / 3 < 110;
    const blocked = /(^|\s)(reserved|disabled|empty)(\s|$)/.test(e.className) || e.disabled === true || dark;
    e.setAttribute('data-dg-seat', out.length);
    out.push({id: out.length, name: (e.dataset.name || e.textContent).match(re)[0],
              x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height, free: !blocked});
  }
  return out;
}"""


def parse_card(text):
    """카드 글자에서 제목, 강의일, 신청기간(시작·끝), 이미 신청한 좌석을 뽑는다."""
    flat = re.sub(r"\s+", " ", text)
    stamp = r"(\d{1,2})/(\d{1,2})\s*(?:\([^)]*\))?\s*(\d{1,2}):(\d{2})"
    title = flat.split("강의일")[0].strip()
    day = re.search(r"강의일\s*(.*?)\s*(?:강의실|신청\s*기간)", flat)
    period = re.search(r"신청\s*기간\s*" + stamp + r"\s*~\s*" + stamp, flat)
    mine = re.search(r"([A-Z]+-\d+-\d+)\s*좌석을\s*신청", flat)
    start = end = None
    if period:
        g = [int(v) for v in period.groups()]
        now = datetime.now(KST)

        def near(month, d, hh, mm):   # 화면에 연도가 없으므로 오늘과 가장 가까운 해로 계산
            found = []
            for y in (now.year - 1, now.year, now.year + 1):
                try:
                    found.append(datetime(y, month, d, tzinfo=KST) + timedelta(hours=hh, minutes=mm))
                except ValueError:   # 윤년이 아닌 해의 2/29
                    pass
            return min(found, key=lambda t: abs(t - now))
        start, end = near(*g[:4]), near(*g[4:])
    return dict(title=title, day=day.group(1) if day else "", start=start, end=end,
                mine=mine.group(1) if mine else None)


def split_sections(seats, width):
    """좌석을 왼쪽부터 1분단, 2분단…으로 나눠 s['section']에 적고 분단 수를 돌려준다.
    세로줄 사이가 통로만큼 벌어졌거나, 옆 세로줄과 좌석 이름의 알파벳이 다르면 다른 분단으로 본다."""
    columns = []
    for s in sorted(seats, key=lambda s: s["x"]):
        if columns and s["x"] - columns[-1][0]["x"] < width / 2:
            columns[-1].append(s)
        else:
            columns.append([s])
    gaps = [b[0]["x"] - a[0]["x"] for a, b in zip(columns, columns[1:])]
    normal = sorted(gaps)[len(gaps) // 2] if gaps else 0
    section, before = 1, None
    for k, col in enumerate(columns):
        letters = {s["name"].split("-")[0] for s in col}
        if k and (gaps[k - 1] > normal + width / 4 or not letters & before):
            section += 1
        before = letters
        for s in col:
            s["section"] = section
    return section


def rank_seats(seats, wanted, max_row, middle=(), skip=()):
    """신청할 순서대로 좌석을 정렬: 지정 좌석 → 가운데 분단 앞줄부터 → (최후) 양 사이드 앞줄부터.
    칠판이 화면 위쪽이므로 위에 있을수록 앞줄. middle은 가운데로 볼 분단 번호(비우면 자동)."""
    if not seats:
        return []
    height = sorted(s["h"] for s in seats)[len(seats) // 2]
    width = sorted(s["w"] for s in seats)[len(seats) // 2]
    rows, last = 0, None
    for s in sorted(seats, key=lambda s: s["y"]):
        if last is None or s["y"] - last > height / 2:
            rows, last = rows + 1, s["y"]
        s["row"] = rows
    count = split_sections(seats, width)
    left, right = min(s["x"] for s in seats), max(s["x"] for s in seats)
    chosen = {m for m in middle if m <= count}
    if not chosen and count >= 3:
        chosen = set(range(2, count))          # 양 끝 분단만 뺀 나머지 (3분단이면 2, 4분단이면 2·3)
    for s in seats:
        if chosen:
            s["middle"] = s["section"] in chosen
        else:                                  # 분단이 1~2개면 폭의 가운데 절반을 '가운데'로 봄
            s["middle"] = abs(s["x"] - (left + right) / 2) <= (right - left) / 4 + 1
    xs = [s["x"] for s in seats if s["middle"]] or [left, right]
    center = (min(xs) + max(xs)) / 2
    free = [s for s in seats if s["free"] and s["name"] not in skip]
    first = [s for name in wanted for s in free if s["name"] == name]
    rest = [s for s in free if s not in first and s["row"] <= max_row]
    rest.sort(key=lambda s: (not s["middle"], s["row"], round(abs(s["x"] - center)), s["x"]))
    return first + rest


def ask(prompt, valid, default):
    while True:
        v = input(prompt).strip() or default
        if v in valid:
            return v
        print("  다시 입력해 주세요.")


class Helper:
    def __init__(self, page, dry):
        self.page, self.dry = page, dry
        self.seat = None          # 지금 신청 중인 좌석 이름
        self.messages = []        # 사이트가 띄운 알림 문구
        self.last_sent = {}      # 종류(새로고침/신청)별 마지막 요청 시각
        page.on("dialog", self.on_dialog)

    def on_dialog(self, d):
        self.messages.append(d.message)
        print(f"  [팝업] {d.message}")
        try:
            if d.type == "alert":
                d.accept()
            elif d.type == "confirm" and not self.dry and self.seat and self.seat in d.message:
                d.accept()
            else:
                d.dismiss()
        except Exception:
            pass

    def pace(self, kind):
        wait = MIN_GAP - (time.time() - self.last_sent.get(kind, 0))
        if wait > 0:
            time.sleep(wait)
        self.last_sent[kind] = time.time()

    def logged_out(self):
        return "/mem/login" in self.page.url

    def goto_list(self):
        """강의 목록으로 이동. 사이트가 스스로 화면을 넘기는 중(로그인 직후 등)이면 끝나길 기다렸다가 다시 이동."""
        for attempt in range(5):
            self.pace("reload")
            try:
                self.page.goto(LIST_URL, wait_until="domcontentloaded")
                return
            except Exception as e:
                if attempt == 4 or not any(w in str(e) for w in ("interrupted by another navigation", "ERR_ABORTED")):
                    raise
                try:
                    self.page.wait_for_load_state("domcontentloaded", timeout=10000)
                except Exception:
                    pass

    def cards(self):
        """강의 목록 화면을 새로 받아서 강의들을 읽는다."""
        self.goto_list()
        if self.logged_out():
            return []
        for _ in range(30):
            try:
                found = self.page.evaluate(JS_CARDS)
            except Exception:     # 화면이 넘어가는 중
                found = []
            if found:
                return [parse_card(t) for t in found]
            self.page.wait_for_timeout(100)
        return []

    def find(self, lecture):
        for i, c in enumerate(self.cards()):
            if (c["title"], c["day"]) == (lecture["title"], lecture["day"]):
                return i, c
        return None, None

    def popup(self):
        """화면에 떠 있는 팝업(SweetAlert) 글자. 없으면 빈 글자."""
        try:
            p = self.page.locator(".swal2-popup:visible")
            return re.sub(r"\s+", " ", p.first.inner_text(timeout=300)).strip() if p.count() else ""
        except Exception:
            return ""

    def seats(self):
        try:
            return self.page.evaluate(JS_SEATS)
        except Exception:         # 화면이 넘어가는 중
            return []

    def open_map(self, lecture):
        """강의의 '좌석 신청'을 눌러 좌석표를 연다. 반환: (좌석 목록, 이미 신청된 좌석)"""
        i, card = self.find(lecture)
        if card is None:
            return [], None
        if card["mine"]:
            return [], card["mine"]
        btn = self.page.locator(f"[data-dg-card='{i}']").locator("a:visible, button:visible").filter(
            has_text=re.compile(r"좌석\s*신청"))
        if btn.count() == 0:
            return [], None
        self.messages.clear()
        btn.first.click(timeout=5000)
        for _ in range(100):      # 최대 10초
            seats = self.seats()
            if seats:
                return seats, None
            if self.messages or self.popup():
                print(f"  사이트 답변: {self.popup() or self.messages[-1]}")
                return [], None
            self.page.wait_for_timeout(100)
        return [], None

    def apply(self, seat):
        """좌석 하나를 신청. 반환: 'dry' / 'sent'(확인까지 누름) / 'skip'(선택 안 됨) / 'stop'(확인창이 이상함)"""
        page, self.seat = self.page, seat["name"]
        self.messages.clear()
        page.evaluate("id => document.querySelector(`[data-dg-seat='${id}']`).click()", seat["id"])
        button = page.locator(".seat-apply-btn:visible, button:visible:text-is('신청하기'), a:visible:text-is('신청하기')")
        try:
            button.first.wait_for(timeout=700)
        except Exception:
            return "skip"
        self.pace("apply")
        button.first.click(timeout=3000)
        text = ""
        for _ in range(50):       # 확인창을 최대 5초 기다림
            text = self.popup()
            if text or self.messages:
                break
            page.wait_for_timeout(100)
        if not text:              # 브라우저 기본 확인창은 on_dialog에서 이미 처리됨
            if not self.messages:
                return "stop"
            return "dry" if self.dry else "sent"
        if self.dry:
            print(f"  확인창: {text}")
            page.locator(".swal2-cancel:visible").first.click(timeout=3000)
            return "dry"
        if not re.search(re.escape(seat["name"]) + r"(?!\d)", text):
            print(f"  예상과 다른 팝업: {text}")
            return "stop"
        page.locator(".swal2-confirm:visible").first.click(timeout=3000)
        for _ in range(150):      # 서버 답을 최대 15초 기다림
            now = self.popup()
            if self.messages or (now and now != text) or "seat_apply" not in page.url:
                break
            page.wait_for_timeout(100)
        answer = self.popup()
        if answer and answer != text:
            print(f"  사이트 답변: {answer}")
        return "sent"

    def save_diag(self, why):
        """화면 구조가 예상과 다를 때, 고치는 데 필요한 부분만 파일로 남긴다."""
        try:
            parts = self.page.evaluate("""() => ['[data-dg-card]', '#seatGroups', '#applyButtonWrap', '.swal2-popup']
                .map(q => { const e = document.querySelector(q);
                            return q + '\\n' + (e ? e.outerHTML.slice(0, 4000) : '(없음)'); }).join('\\n\\n')""")
            with open(DIAG_FILE, "w", encoding="utf-8") as f:
                f.write(f"{why}\n{self.page.url.split('?')[0]}\n\n{parts}\n")
            print(f"  화면 구조를 '{os.path.basename(DIAG_FILE)}'에 저장했어요. 이 파일을 보여주면 고칠 수 있어요.")
        except Exception:
            pass


def open_browser(pw):
    profile = os.path.join(HERE, "dugak_profile")
    exe = clicker.find_browser("chrome")
    if exe:
        try:
            return clicker.launch_cdp(pw, exe, profile)
        except Exception as e:
            print(f"[안내] 크롬을 열지 못해 기본 브라우저로 엽니다. ({str(e).splitlines()[0][:100]})")
    return pw.chromium.launch_persistent_context(
        profile + "_basic", headless=bool(os.environ.get("CLICKER_HEADLESS")), no_viewport=True)


def choose(helper):
    """로그인 확인 → 강의와 자리 취향 고르기."""
    while True:
        input("\n브라우저에서 '학생 ID'로 로그인한 뒤, 이 창에서 Enter를 누르세요... ")
        try:
            cards = helper.cards()
        except Exception as e:
            print(f"화면을 여는 데 실패했어요. 잠시 뒤 다시 Enter를 눌러 주세요. ({str(e).splitlines()[0][:80]})")
            continue
        if cards:
            break
        if helper.logged_out():
            print("아직 로그인이 안 됐어요.")
        else:
            print("좌석 신청할 강의가 보이지 않아요. (학생 ID인지, 목록에 강의가 있는지 확인하세요)")
            helper.save_diag("강의 목록을 읽지 못함")
    print()
    for n, c in enumerate(cards, 1):
        when = f"{c['start']:%m/%d %H:%M} ~ {c['end']:%m/%d %H:%M}" if c["start"] else "신청기간 못 읽음"
        print(f"  {n}. {c['title']}  [강의일 {c['day']}]\n       신청기간 {when}"
              + (f"  ※ 이미 {c['mine']} 신청됨" if c["mine"] else ""))
    lecture = cards[int(ask("\n강의 번호 : ", [str(i + 1) for i in range(len(cards))], "")) - 1]
    print("\n자리 순서: 가운데 분단 앞줄부터 → 가운데가 다 차면 최후로 양 사이드")
    middle = {int(v) for v in re.findall(r"\d+", input(
        "가운데로 볼 분단 번호 (왼쪽부터 1, 2, 3… / 예: 2 또는 2,3 / 그냥 Enter = 양 끝만 빼고 자동) : "))}
    max_row = int(ask("몇 번째 줄까지 괜찮아요? (그냥 Enter = 5) : ", [str(i) for i in range(1, 51)], "5"))
    wanted = re.findall(r"[A-Z]+-\d+-\d+", input(
        "꼭 먼저 시도할 좌석이 있으면 순서대로 (예: A-1-7, A-1-6 / 없으면 Enter) : ").upper())
    return lecture, wanted, max_row, middle


def wait_for_open(helper, lecture):
    """신청 시작 시각까지 기다림. 기다리는 동안 4분마다 새로고침해서 로그인을 유지."""
    offset = clicker.server_offset(BASE + "/robots.txt")
    if offset is None:
        offset = clicker.server_offset_browser(helper.page)
    target = lecture["start"].timestamp()
    if target - (time.time() + offset) > 0:
        print(f"\n{lecture['start']:%m/%d %H:%M} (한국시간)까지 기다립니다. 컴퓨터가 절전 모드로 꺼지지 않게 해 주세요.")
    while True:
        remain = target - (time.time() + offset)
        if remain <= 180:
            break
        time.sleep(min(240, remain - 180))
        try:
            helper.cards()
            if helper.logged_out():
                print("\a\n!! 로그인이 풀렸어요. 브라우저에서 다시 로그인해 주세요 !!")
            else:
                print(f"  로그인 유지 확인 (남은 시간 {(target - time.time() - offset) / 60:.0f}분)")
        except Exception as e:
            print(f"  (새로고침 실패: {str(e).splitlines()[0][:60]})")
    clicker.wait_until(target, offset)


def run(helper, lecture, wanted, max_row, middle):
    """좌석표 열기 → 순위대로 신청 → 목록 화면에서 실제로 신청됐는지 확인."""
    skip, seats, deadline, tries = set(), [], time.time() + RETRY_SECONDS, 0
    while tries < MAX_TRIES:
        if not seats:
            try:
                seats, mine = helper.open_map(lecture)
            except Exception as e:
                print(f"  화면 열기 실패 ({str(e).splitlines()[0][:70]})")
                seats, mine = [], None
            if mine:
                return f"✅ {mine} 좌석이 신청되어 있습니다."
            if helper.logged_out():
                return "❌ 로그인이 풀렸습니다. 브라우저에서 바로 로그인해서 직접 신청하세요!"
            if not seats:
                if time.time() > deadline:
                    helper.save_diag("좌석표를 열지 못함")
                    return "❌ 좌석표가 열리지 않았습니다. 브라우저에서 직접 신청하세요."
                print("  아직 좌석표가 안 열렸어요 → 다시 확인")
                continue
        order = rank_seats(seats, wanted, max_row, middle, skip)
        if not order:
            return f"❌ {max_row}번째 줄까지 빈자리가 없습니다. 브라우저에서 직접 골라 주세요."
        seat = order[0]
        if not skip:
            print(f"  강의실: {max(s['section'] for s in seats)}개 분단으로 보임 / 시도할 순서: "
                  + ", ".join(s["name"] for s in order[:8]) + " …")
        skip.add(seat["name"])
        print(f"  → {seat['name']} ({seat['row']}번째 줄, {'가운데' if seat['middle'] else '사이드'}) 시도")
        result = helper.apply(seat)
        if result == "skip":      # 눌러도 선택되지 않는 자리 → 서버에 보낸 것 없이 다음 자리
            if len(skip) >= 40:
                helper.save_diag("좌석을 눌러도 신청하기 버튼이 안 나옴")
                return "❌ 좌석이 선택되지 않습니다. 브라우저에서 직접 신청하세요."
            continue
        if result == "dry":
            return f"🟡 연습 끝: 실전이었다면 {seat['name']} 좌석을 신청했을 거예요. (실제 신청은 안 함)"
        if result == "stop":
            helper.save_diag("신청 확인창이 예상과 다름")
            return "❌ 확인창이 예상과 달라 멈췄습니다. 브라우저 화면을 보고 직접 이어서 하세요."
        # 'sent': 팝업 문구로 추측하지 않고, 목록 화면에 신청좌석이 찍혔는지로만 판단
        tries += 1
        card = None
        for _ in range(3):
            try:
                card = helper.find(lecture)[1]
            except Exception:
                card = None
            if card:
                break
        if card is None:          # 확인이 안 되면 중복 신청을 피하려고 멈춤
            return "⚠️ 신청은 보냈지만 결과를 확인하지 못했습니다. 브라우저에서 꼭 직접 확인하세요."
        if card["mine"]:
            return f"✅ 신청 완료! {card['mine']} 좌석"
        print("  신청되지 않았어요 (다른 사람이 먼저 잡은 듯) → 다음 자리")
        seats = []                # 최신 좌석표를 다시 받음
        deadline = time.time() + RETRY_SECONDS
    return "❌ 여러 자리를 시도했지만 실패했습니다. 브라우저에서 직접 신청하세요."


def main():
    print("==========================================")
    print("  두각학원 좌석신청 도우미")
    print("==========================================")
    print("  1. 연습 (좌석 고르기까지만, 마지막 확인창에서 '취소')")
    print("  2. 실전 (실제로 신청)")
    dry = ask("\n번호 : ", ["1", "2"], "") == "1"
    with sync_playwright() as pw:
        ctx = open_browser(pw)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        helper = Helper(page, dry)
        helper.goto_list()
        lecture, wanted, max_row, middle = choose(helper)
        now = datetime.now(KST)
        if lecture["mine"]:
            result = f"이미 {lecture['mine']} 좌석이 신청돼 있어요. 바꾸려면 사이트에서 직접 '신청 취소' 후 다시 실행하세요."
        elif lecture["start"] is None:
            helper.save_diag("신청기간을 읽지 못함")
            result = "❌ 신청기간을 읽지 못했습니다."
        elif lecture["end"] < now:
            result = "신청기간이 끝난 강의입니다."
        elif dry and lecture["start"] > now:
            result = "🟡 강의 목록은 잘 읽혔어요. 아직 신청기간 전이라 좌석 고르기 연습은 할 수 없어요."
        else:
            wait_for_open(helper, lecture)
            result = run(helper, lecture, wanted, max_row, middle)
        print(f"\n\a결과: {result}")
        input("\n브라우저를 확인한 뒤 Enter를 누르면 종료됩니다... ")
        try:
            ctx.close()
        except Exception:
            pass


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n멈췄습니다.")
    except Exception as e:
        import traceback
        print(f"\n[오류가 났어요] {e}")
        traceback.print_exc()
        input("\n이 창을 캡처해서 보여주세요. Enter를 누르면 닫힙니다... ")

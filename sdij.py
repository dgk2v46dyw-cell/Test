"""
시대인재 수강신청 도우미 (myclass.sdij.com)

더블클릭 → 1(예행연습: 목동, 실제 신청 안 함) 또는 2(실전: 대치 오늘 19:00) 선택
→ 열린 브라우저에서 '아이디로 로그인하기'로 로그인해 강좌 목록(또는 '신청기간이 아닙니다') 화면까지 이동
→ 검은 창에서 Enter.

신청할 강좌는 같은 폴더의 '강좌목록.txt'에 우선순위대로 적습니다 (없으면 예시 파일을 만들어 줍니다).
  형식:  과목 | 강좌 이름 일부      예)  국어 | 방동진T 국어 정규 일 13:30
"""

import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.request import Request, urlopen

HERE = os.path.dirname(os.path.abspath(__file__))


class _Tee:
    """화면 출력 내용을 '시대인재기록.txt'에도 남김 (창이 닫혀도 확인 가능)."""
    def __init__(self, stream, path):
        self.stream, self.file = stream, open(path, "a", encoding="utf-8")

    def write(self, text):
        self.stream.write(text)
        self.file.write(text)
        self.file.flush()

    def flush(self):
        self.stream.flush()


sys.stdout = _Tee(sys.stdout, os.path.join(HERE, "시대인재기록.txt"))

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("처음 실행이라 필요한 프로그램을 설치합니다. 5~10분 정도 기다려 주세요. 창을 닫지 마세요!\n")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "playwright"])
    subprocess.check_call([sys.executable, "-m", "playwright", "install", "chromium"])
    print("\n설치 완료!\n")
    from playwright.sync_api import sync_playwright

# ───────────────────────── 설정 ─────────────────────────
MODES = {
    "1": dict(name="예행연습 - 목동 (실제 신청 안 함: 확인창에서 '아니오')",
              url="https://myclass.sdij.com/recruitment?recruitmentSerialNo=185&instituteName=sdij",
              open_at=None, dry_run=True, keepalive=20),
    "2": dict(name="실전 - 대치 2027 예비고3 겨울방학 수강신청 (오늘 19:00)",
              url="https://myclass.sdij.com/recruitment?recruitmentSerialNo=180&instituteName=sdij",
              open_at="2026-11-28 19:00:00", dry_run=False, keepalive=240),
}
REHEARSAL_TARGETS = [  # 목동 화면에서 확인된 강좌 (연습용, 실제 신청 안 함)
    ("국어", "방동진T 국어 정규 일 13:30"),            # '신청하기' 경로 연습
    ("국어", "강지연T 국어 서바이벌 프리미엄 팀"),     # '마감 대기등록' 경로 연습
    ("수학", "이런강좌는없음T 연습용"),                # 과목 탭 전환 + 못 찾는 경우 연습
]
TARGET_FILE = os.path.join(HERE, "강좌목록.txt")
TARGET_EXAMPLE = """# 신청할 강좌를 우선순위 순서대로 한 줄에 하나씩 적으세요.
# 형식:  과목 | 핵심 단어들 (띄어쓰기로 구분)
#  - 과목: 화면 위쪽 과목 버튼 이름 (국어, 영어, 수학, 과학, 사회, 한국사, 수리논술, 인문논술)
#          거기서 못 찾으면 다른 과목 탭도 자동으로 찾아봅니다.
#  - 핵심 단어: 첫 단어는 선생님 이름(필수), '요일 시간'도 필수 (예: 일 13:30).
#    나머지 단어는 참고용: 후보가 여럿이면 더 많이 맞는 강좌를 고르고, 안 맞아도 경고만 하고 신청합니다.
#    '확통/확률과통계'처럼 / 로 쓰면 둘 중 하나만 맞아도 됩니다.
#  - 시간은 13:30 처럼 24시간 형식으로. 요일을 바로 앞에 쓰면 함께 맞춰 봅니다 (예: 일 13:30)
#    (9:00 은 19:00 과 헷갈리지 않게 처리됩니다)
#  - 줄 맨 앞에 # 이 있으면 무시합니다.
"""
APPLY_TEXTS = ("신청하기", "마감 대기등록")

# 서버로 가는 요청 사이 최소 간격(초): 사람보다 빠르게 서버를 두드리지 않도록
MIN_GAP = {"reload": 1.0, "apply": 0.7}
_last_sent = {}


def pace(kind):
    """같은 종류의 직전 요청 이후 최소 간격이 지나기 전이면 그만큼 기다린다."""
    gap = MIN_GAP[kind]
    last = _last_sent.get(kind)
    if last is not None:
        wait = gap - (time.time() - last)
        if wait > 0:
            time.sleep(wait)
    _last_sent[kind] = time.time()
DONE_TEXTS = ("신청완료", "대기접수완료")
LIST_TEXTS = APPLY_TEXTS + DONE_TEXTS + ("접수마감",)


# ───────────────────────── 시간 ─────────────────────────
def server_offset(url, samples=40):
    """사이트 서버 시계 - 내 PC 시계 (초). Date 헤더의 '초가 바뀌는 순간'을 잡아 정밀하게 추정."""
    def server_second():
        t0 = time.time()
        with urlopen(Request(url, method="HEAD"), timeout=5) as r:
            date = r.headers["Date"]
        t1 = time.time()
        return parsedate_to_datetime(date).timestamp(), (t0 + t1) / 2

    try:
        prev, _ = server_second()
        for _ in range(samples):
            srv, local = server_second()
            if srv != prev:
                return srv - local
            prev = srv
            time.sleep(0.05)
        return srv - local + 0.5
    except Exception as e:
        print(f"[경고] 서버 시간 확인 실패({e}). 내 PC 시계를 그대로 사용합니다.")
        return 0.0


def wait_until(target_ts, offset):
    while True:
        remain = target_ts - (time.time() + offset)
        if remain <= 0:
            return
        time.sleep(remain - 0.9 if remain > 1 else 0.001)


# ───────────────────────── 강좌 목록 ─────────────────────────
def load_targets():
    if not os.path.exists(TARGET_FILE):
        with open(TARGET_FILE, "w", encoding="utf-8") as f:
            f.write(TARGET_EXAMPLE)
    targets = []
    with open(TARGET_FILE, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "|" not in line:
                print(f"[경고] 형식이 틀린 줄은 건너뜁니다 ('|' 없음): {line}")
                continue
            subject, name = (x.strip() for x in line.split("|", 1))
            if subject and name:
                targets.append((subject, name))
    return targets


# ───────────────────────── 메인 ─────────────────────────
def main():
    print("==========================================")
    print("  시대인재 수강신청 도우미")
    print("==========================================")
    for k, m in MODES.items():
        print(f"  {k}. {m['name']}")
    while True:
        pick = input("\n번호 입력 후 Enter : ").strip()
        if pick in MODES:
            break
        print("1 또는 2만 입력해 주세요.")
    mode = MODES[pick]
    dry = mode["dry_run"]

    targets = REHEARSAL_TARGETS if dry else load_targets()
    if not targets:
        print(f"\n'강좌목록.txt'에 신청할 강좌가 없습니다. 파일을 열어 예시처럼 적은 뒤 다시 실행하세요.\n  → {TARGET_FILE}")
        return
    print(f"\n===== 실행 {datetime.now():%Y-%m-%d %H:%M:%S} / {mode['name']} =====")
    print("신청 순서:")
    for i, (sub, name) in enumerate(targets, 1):
        print(f"  {i}순위  [{sub}] {name}")

    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(os.path.join(HERE, "sdij_profile"),
                                                    headless=False, no_viewport=True)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        alerts = []

        def on_dialog(d):
            alerts.append(d.message)
            print(f"\n[팝업] {d.message}")
            try:
                d.accept()
            except Exception:
                pass
        page.on("dialog", on_dialog)
        page.goto(mode["url"])

        # ── 화면 상태 판단 ──
        def visible_text(t, exact=True):
            try:
                loc = page.get_by_text(t, exact=exact)
                return any(loc.nth(i).is_visible() for i in range(min(loc.count(), 5)))
            except Exception:
                return False

        def login_state():
            if visible_text("아이디로 로그인하기") or visible_text("인증번호 받기"):
                return False
            if visible_text("나의 신청 현황", exact=False) or visible_text("신청기간이 아닙니다.", exact=False):
                return True
            return None

        def list_ready():
            for t in LIST_TEXTS:
                try:
                    if page.get_by_role("button", name=t, exact=True).count() > 0:
                        return True
                except Exception:
                    pass
            return False

        def warn_logged_out():
            for _ in range(3):
                print("\a")
            print("!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!")
            print("!!  로그인이 풀렸습니다! 브라우저에서 '아이디로 로그인하기'로  !!")
            print("!!  다시 로그인해서 강좌 화면까지 들어가 주세요               !!")
            print("!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!")

        print("\n브라우저에서 '아이디로 로그인하기'로 로그인하고,")
        print("강좌 목록 또는 '신청기간이 아닙니다' 화면이 보이면 이 창에서 Enter를 누르세요.")
        while True:
            input("\n준비되면 Enter... ")
            if login_state() is False:
                print("[확인] 아직 로그인 화면이 보입니다. 로그인해서 강좌 화면까지 들어간 뒤 다시 Enter를 누르세요.")
                continue
            break

        offset = server_offset("https://myclass.sdij.com/")
        print(f"서버 시계 차이: {offset:+.3f}초 (서버가 {'빠름' if offset > 0 else '느림'})")

        if mode["open_at"]:
            target_ts = datetime.strptime(mode["open_at"], "%Y-%m-%d %H:%M:%S").timestamp()
        else:  # 예행연습: 30초 뒤를 '오픈 시각'으로 가정
            target_ts = time.time() + offset + 30
        print(f"오픈 시각(서버 기준): {datetime.fromtimestamp(target_ts):%H:%M:%S}  → 대기 시작")

        # ── 기다리는 동안 로그인 유지 (새로고침) ──
        while True:
            remain = target_ts - (time.time() + offset)
            if remain <= 60 and not dry:
                break
            if dry and remain <= 10:
                break
            time.sleep(max(1.0, min(mode["keepalive"], remain - (10 if dry else 60))))
            try:
                page.reload(wait_until="domcontentloaded")
                page.wait_for_timeout(2500)
            except Exception as e:
                print(f"  (로그인 유지 새로고침 실패: {str(e).splitlines()[0][:60]})")
                continue
            st = login_state()
            left = target_ts - (time.time() + offset)
            if st is False:
                warn_logged_out()
            elif st is True:
                print(f"  로그인 유지 확인 ✓ (남은 시간 {left / 60:.1f}분)")
            else:
                print(f"  새로고침 완료 (남은 시간 {left / 60:.1f}분) - 브라우저에 로그인돼 있는지 눈으로 확인하세요")

        wait_until(target_ts, offset)
        t0 = time.time()

        # ── 오픈 ──
        # 1) 새로고침 없이 먼저: 강좌 버튼이 이미 화면에 있으면(정각에 버튼이 바뀌는 방식) 그대로 진행
        ready = list_ready()
        if ready:
            print("  강좌 버튼이 이미 화면에 있음 → 새로고침 없이 바로 신청 진행")
        else:
            # 화면이 저절로 바뀌는지 1초만 지켜봄 (코드상 '신청기간이 아닙니다'는 저절로 안 바뀜)
            for _ in range(10):
                page.wait_for_timeout(100)
                if list_ready():
                    ready = True
                    print(f"  화면이 저절로 바뀜 → 새로고침 없이 진행 ({time.time() - t0:.2f}초)")
                    break
            if not ready:
                print("  화면에 강좌 목록이 없음('신청기간이 아닙니다') → 새로고침해서 목록을 불러옵니다")

        # 2) 그래도 목록이 없을 때만 새로고침
        for attempt in range(1, 41):
            if ready:
                break
            try:
                pace("reload")
                page.reload(wait_until="domcontentloaded", timeout=60000)
            except Exception as e:
                print(f"  [{attempt}] 새로고침 문제({str(e).splitlines()[0][:60]}) → 다시")
                time.sleep(0.3)
                continue
            # 서버가 느려도 응답이 올 때까지 기다림 (성급한 새로고침은 줄을 다시 서는 것과 같음)
            deadline = time.time() + 40
            slow_note = False
            while time.time() < deadline:
                if list_ready():
                    ready = True
                    break
                if visible_text("신청기간이 아닙니다.", exact=False):
                    break
                if login_state() is False:
                    break
                if visible_text("오류가 발생했습니다", exact=False) or visible_text("다시 시도", exact=True):
                    break
                if not slow_note and time.time() > deadline - 35:
                    print("  서버 응답이 느립니다. 새로고침하지 않고 계속 기다리는 중... (브라우저 건드리지 마세요)")
                    slow_note = True
                page.wait_for_timeout(100)
            if ready:
                print(f"  강좌 목록 열림! ({attempt}번째 새로고침, {time.time() - t0:.2f}초)")
                break
            if login_state() is False:
                warn_logged_out()
                print("  로그인 후 강좌 화면으로 돌아오면 자동으로 이어서 진행합니다...")
                for _ in range(600):
                    page.wait_for_timeout(500)
                    if login_state() is not False:
                        break
                continue
            print(f"  [{attempt}] 아직 목록이 안 열림 → 다시 새로고침")
            time.sleep(0.2)
        if not ready:
            print("\n강좌 목록이 열리지 않았습니다. 브라우저에서 직접 신청해 주세요!")
            input("Enter를 누르면 종료합니다... ")
            return

        # ── 우선순위대로 신청 ──
        results = []
        current_subject = None
        for subject, name in targets:
            res = apply_one(page, subject, name, current_subject, dry, alerts)
            current_subject = subject
            results.append((subject, name, res))
            print(f"  → [{subject}] {name} : {res}")

        print("\n================ 결과 요약 ================")
        for subject, name, res in results:
            print(f"  [{subject}] {name}\n      {res}")
        print(f"  (오픈 후 {time.time() - t0:.1f}초)")
        if dry:
            print("\n  ※ 예행연습이라 확인창에서 '아니오'를 눌렀습니다. 실제 신청은 되지 않았어요.")
        else:
            print("\n  ※ 브라우저의 '나의 신청 현황' 탭에서 최종 확인하세요.")
        input("\n결과를 확인한 뒤 Enter를 누르면 브라우저가 닫힙니다... ")
        ctx.close()


SUBJECT_TABS = ("국어", "영어", "수학", "과학", "사회", "한국사", "수리논술", "인문논술")


def _click_subject(page, subject):
    """과목 탭을 누르고 목록이 그려질 때까지 기다림. 성공하면 True."""
    try:
        page.get_by_text(subject, exact=True).first.click(timeout=10000)
    except Exception:
        return False
    for _ in range(150):  # 최대 15초 (서버가 느릴 때 대비)
        page.wait_for_timeout(100)
        try:
            if page.locator("div.py-6 button").count() > 0:
                break
            if page.get_by_text("해당 조건의 강좌가 없습니다", exact=False).count() > 0:
                break
        except Exception:
            pass
    page.wait_for_timeout(150)
    return True


DAYS = ("월", "화", "수", "목", "금", "토", "일")


def _parse_keywords(keywords):
    """필수 조건(선생님 이름 + 요일·시간)과 참고 조건(나머지 단어)으로 나눔."""
    required, preferred, i = [], [], 0
    while i < len(keywords):
        kw = keywords[i]
        nxt = keywords[i + 1] if i + 1 < len(keywords) else ""
        if kw in DAYS and re.fullmatch(r"\d{1,2}:\d{2}", nxt):
            h, m = nxt.split(":")
            # '9:00'이 '19:00'에 걸리지 않게 앞에 숫자가 없을 때만 (09:00 / 9:00 둘 다 인정)
            required.append(re.compile(rf"{kw}\s*(?<!\d)0?{int(h)}:{m}"))
            i += 2
            continue
        if re.fullmatch(r"\d{1,2}:\d{2}", kw):
            h, m = kw.split(":")
            required.append(re.compile(rf"(?<!\d)0?{int(h)}:{m}"))
        elif i == 0:
            required.append(kw)            # 첫 단어 = 선생님 이름 (필수)
        else:
            preferred.append(kw.split("/"))  # 나머지 = 참고 ('확통/확률과통계' = 둘 중 하나)
        i += 1
    return required, preferred


def _find_cards(page, keywords):
    """필수 조건이 모두 맞는 강좌 칸들을, 참고 단어가 많이 맞는 순으로. [(칸, 빠진 참고 단어들)]"""
    required, preferred = _parse_keywords(keywords)
    cards = page.locator("div.py-6")
    for r in required:
        cards = cards.filter(has_text=r)
    found = []
    try:
        for i in range(min(cards.count(), 20)):
            c = cards.nth(i)
            if c.locator("button").count() != 1:
                continue
            text = " ".join(c.inner_text(timeout=3000).split())
            missing = ["/".join(alts) for alts in preferred if not any(a in text for a in alts)]
            found.append((c, missing))
    except Exception:
        pass
    found.sort(key=lambda x: len(x[1]))  # 참고 단어가 많이 맞는 것 먼저 (같으면 화면 순서)
    return found


def apply_one(page, subject, name, current_subject, dry, alerts):
    """한 강좌 신청. 결과 문장을 돌려준다."""
    keywords = name.split()

    # 1) 적어 둔 과목 탭에서 찾고, 없으면 다른 과목 탭도 찾아봄
    order = [subject] + [t for t in SUBJECT_TABS if t != subject]
    found, where = [], None
    for tab in order:
        if not _click_subject(page, tab):
            if tab == subject:
                print(f"    ('{subject}' 과목 버튼을 못 찾아 다른 과목에서 찾습니다)")
            continue
        found = _find_cards(page, keywords)
        if found:
            where = tab
            break
        if tab == subject:
            print(f"    ('{subject}'에서 못 찾음 → 다른 과목 탭에서 찾는 중...)")
    if not found:
        return f"강좌를 찾지 못했습니다 (핵심 단어: {' / '.join(keywords)})"
    n = len(found)
    card, missing = found[0]
    note = f" ['{where}' 탭에서 찾음]" if where != subject else ""
    if missing:
        note += f" (주의: '{', '.join(missing)}'는 강좌에 없었지만 선생님·요일·시간이 맞아 신청했어요)"
    if n > 1:
        note += f" (주의: 선생님·요일·시간이 같은 강좌가 {n}개라 참고 단어가 더 많이 맞는 것을 골랐어요)"
    try:
        title_txt = " ".join(card.inner_text(timeout=3000).split())
        print(f"    찾은 강좌: {title_txt[:80]}")
    except Exception:
        pass
    btn = card.locator("button").first

    for attempt in range(3):
        try:
            label = btn.inner_text(timeout=10000).strip()
        except Exception:
            return "신청 버튼을 찾지 못했습니다" + note
        # 정각 직후 버튼 글자가 바뀌는 중일 수 있으니 최대 5초 지켜봄
        for _ in range(50):
            if label in APPLY_TEXTS or label in DONE_TEXTS:
                break
            page.wait_for_timeout(100)
            try:
                label = btn.inner_text(timeout=2000).strip()
            except Exception:
                pass
        if label in DONE_TEXTS:
            return f"이미 '{label}' 상태입니다" + note
        if label not in APPLY_TEXTS:
            return f"'{label}' 상태라 신청할 수 없습니다" + note
        kind = "대기 신청" if label == "마감 대기등록" else "신청"

        # 3) 버튼 → 확인창(네/아니오)
        btn.click(timeout=3000)
        yes = page.get_by_role("button", name="네", exact=True)
        no = page.get_by_role("button", name="아니오", exact=True)
        try:
            yes.wait_for(state="visible", timeout=10000)
        except Exception:
            return f"'{label}'을 눌렀지만 확인창이 안 떴습니다 (브라우저 확인)" + note
        if dry:
            no.click(timeout=3000)
            return f"[연습 OK] '{label}' → 확인창 '네/아니오' 정상 → '아니오' 누름 (실제 {kind} 안 함)" + note

        alerts.clear()
        pace("apply")
        yes.click(timeout=3000)

        # 4) 결과: 안내창('확인') 또는 브라우저 알림
        ok_btn = page.get_by_role("button", name="확인", exact=True)
        msg = None
        for _ in range(600):  # 최대 60초 (서버가 느려도 기다림. 이 사이에 다시 누르지 않음)
            if alerts:
                msg = alerts[-1]
                break
            try:
                if ok_btn.count() > 0 and ok_btn.last.is_visible():
                    try:
                        msg = ok_btn.last.locator("xpath=ancestor::div[.//p][1]").inner_text(timeout=1000)
                    except Exception:
                        msg = "(안내 문구 읽기 실패)"
                    ok_btn.last.click(timeout=2000)
                    break
            except Exception:
                pass
            page.wait_for_timeout(100)
        msg = " ".join((msg or "결과 안내가 안 보였습니다").split())
        if msg.endswith(" 확인"):
            msg = msg[:-3]
        if (("실패" in msg and "다시 시도" in msg) or "오류가 발생" in msg) and attempt < 2:
            print(f"    {msg} → 다시 시도")
            page.wait_for_timeout(300)
            continue
        return f"{kind} 시도 → {msg}" + note
    return "3번 시도했지만 실패했습니다" + note


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        import traceback
        print(f"\n[오류가 났어요] {e}")
        traceback.print_exc(file=sys.stdout)
        print("이 창을 캡처하거나 같은 폴더의 '시대인재기록.txt'를 보여주세요.")
    input("\nEnter를 누르면 창이 닫힙니다...")

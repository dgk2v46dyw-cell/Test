"""
정해진 시각에 웹페이지의 버튼을 '한 번' 클릭해 주는 프로그램.

- 로그인, 좌석/옵션 선택, 결제 같은 건 하지 않습니다. 오직 지정한 버튼 클릭만 합니다.
- 브라우저 창이 실제로 뜨므로, 로그인과 페이지 이동은 사용자가 직접 해 둡니다.
- 사이트 서버 시계를 기준으로 시간을 맞춥니다(내 PC 시계가 틀려도 보정).

가장 쉬운 사용법: 이 파일을 더블클릭 → 날짜 숫자 입력 → 로그인 → Enter.
(처음 실행할 때 필요한 것들을 자동으로 설치합니다. 5~10분 걸릴 수 있어요.)

직접 옵션을 줄 때 예:
    python clicker.py --url "https://example.com/apply" \
                      --selector "#applyBtn" \
                      --time "2026-11-24 10:00:00"
"""

import argparse
import os
import socket
import subprocess
import sys
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.request import ProxyHandler, Request, build_opener, urlopen

HERE = os.path.dirname(os.path.abspath(__file__))


class _Tee:
    """화면에 찍히는 글자를 '클릭기록.txt'에도 남긴다 (창이 닫혀도 확인 가능)."""
    def __init__(self, stream, path):
        self.stream, self.file = stream, open(path, "a", encoding="utf-8")
    def write(self, text):
        self.stream.write(text)
        self.file.write(text)
        self.file.flush()
    def flush(self):
        self.stream.flush()


sys.stdout = _Tee(sys.stdout, os.path.join(HERE, "클릭기록.txt"))

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("처음 실행이라 필요한 프로그램을 설치합니다. 5~10분 정도 기다려 주세요. 창을 닫지 마세요!\n")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "playwright"])
    subprocess.check_call([sys.executable, "-m", "playwright", "install", "chromium"])
    print("\n설치 완료!\n")
    from playwright.sync_api import sync_playwright

EVENT_NAME = "주예지 레디X오픈런 [대수] 교재 선착순 광클 이벤트 (매일 오후 6시, 200권)"
EVENT_URL = "https://www.mimacstudy.com/ex/t1049/2026/1204/088123_indexfull.ds"
EVENT_DATES = [(12, 6), (12, 7)]   # 남은 이벤트 날짜 (12/4, 12/5는 마감)
EVENT_TIME = "18:00:00"                      # 오후 6시


def easy_mode_args():
    """옵션 없이 더블클릭했을 때: 다음 이벤트 날짜 오후 6시로 설정 (Enter만 누르면 됨)."""
    now = datetime.now()
    upcoming = [(m, d) for m, d in EVENT_DATES
                if datetime.strptime(f"2026-{m:02d}-{d:02d} {EVENT_TIME}", "%Y-%m-%d %H:%M:%S") > now]
    if not upcoming:
        print("이벤트가 모두 끝났습니다.")
        sys.exit(0)
    m, d = upcoming[0]
    print("==========================================")
    print(f"  {EVENT_NAME}")
    print("==========================================")
    print(f"신청할 날짜: {m}월 {d}일 오후 6시")
    ans = input("이 날짜가 맞으면 Enter, 다른 날이면 '일'만 숫자로 입력 (예: 2) : ").strip()
    if ans.isdigit():
        pick = [(mm, dd) for mm, dd in EVENT_DATES if dd == int(ans)]
        if pick:
            m, d = pick[0]
        else:
            print("이벤트 날짜가 아니라서 원래 날짜로 진행합니다.")
    print(f"\n[{m}월 {d}일 오후 6시] 정각에 새로고침 후 '신청하기'를 1번 누릅니다.")
    print("잠시 후 열리는 브라우저에서 로그인하고,")
    print(f"{m}월 {d}일 '신청하기' 버튼이 보이면 이 창으로 돌아와 Enter를 누르세요.\n")
    return ["--reload", "--ready", "eventCheck", "--url", EVENT_URL,
            "--selector", f"li:has-text('{m}월 {d}일') button.btn_enter",
            "--time", f"2026-{m:02d}-{d:02d} {EVENT_TIME}"]


BROWSER_PATHS = {
    "chrome": [r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
               r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
               r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
               "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"],
    "whale": [r"%ProgramFiles%\Naver\Naver Whale\Application\whale.exe",
              r"%ProgramFiles(x86)%\Naver\Naver Whale\Application\whale.exe",
              r"%LOCALAPPDATA%\Naver\Naver Whale\Application\whale.exe",
              "/Applications/Whale.app/Contents/MacOS/Whale"],
}
BROWSER_NAMES = {"chrome": "크롬", "whale": "네이버 웨일"}


REG_EXE = {"chrome": "chrome.exe", "whale": "whale.exe"}


def _from_registry(exe_name):
    """윈도우에 등록된 설치 위치(App Paths)에서 찾기."""
    try:
        import winreg
    except ImportError:
        return None
    key = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (0, getattr(winreg, "KEY_WOW64_32KEY", 0)):
            try:
                with winreg.OpenKey(root, key, 0, winreg.KEY_READ | view) as k:
                    path = winreg.QueryValue(k, None)
                    path = path.strip('"')
                    if os.path.isfile(path):
                        return path
            except OSError:
                pass
    return None


def find_browser(kind):
    """설치된 크롬/웨일 실행 파일 위치 (없으면 None). 기본 위치 → 윈도우 등록 정보 순서로 찾음."""
    for c in BROWSER_PATHS.get(kind, []):
        path = os.path.expandvars(c)
        if os.path.isfile(path):
            return path
    if kind in REG_EXE:
        return _from_registry(REG_EXE[kind])
    return None


def launch_cdp(pw, exe, profile):
    """크롬/웨일을 프로그램과 따로 띄운 뒤 연결 (평소 쓰는 창과 별개인 전용 창)."""
    no_proxy = build_opener(ProxyHandler({}))

    def alive(port):
        try:
            with no_proxy.open(f"http://127.0.0.1:{port}/json/version", timeout=1) as r:
                return r.status == 200
        except Exception:
            return False

    with socket.socket() as sck:
        sck.bind(("127.0.0.1", 0))
        port = sck.getsockname()[1]
    args = [exe, f"--user-data-dir={profile}", f"--remote-debugging-port={port}",
            "--no-first-run", "--no-default-browser-check", "--start-maximized", "about:blank"]
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if os.name == "nt":
        kw["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            args.insert(1, "--no-sandbox")
        if os.environ.get("CLICKER_HEADLESS"):
            args.insert(1, "--headless=new")
    subprocess.Popen(args, **kw)
    for _ in range(300):
        if alive(port):
            break
        time.sleep(0.1)
    else:
        raise RuntimeError("브라우저가 연결을 받지 않았습니다 (이 프로그램이 띄운 창이 이미 열려 있으면 닫고 다시 실행)")
    browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
    return browser.contexts[0] if browser.contexts else browser.new_context()


def server_offset(url: str, samples: int = 40) -> float:
    """사이트 서버 시계 - 내 PC 시계 (초). 서버 Date 헤더의 '초가 바뀌는 순간'을 잡아 1초보다 정밀하게 추정."""
    def server_second():
        t0 = time.time()
        with urlopen(Request(url, method="HEAD"), timeout=5) as r:
            date = r.headers["Date"]
        t1 = time.time()
        return parsedate_to_datetime(date).timestamp(), (t0 + t1) / 2

    try:
        prev_srv, _ = server_second()
        for _ in range(samples):
            srv, local = server_second()
            if srv != prev_srv:  # 방금 서버 시계의 초가 넘어감 → 이때 서버 시각 ≈ srv + 0
                return srv - local
            prev_srv = srv
            time.sleep(0.05)
        return srv - local + 0.5  # 경계를 못 잡으면 평균 오차(0.5초) 보정
    except Exception as e:
        print(f"  (직접 서버 시간 확인 실패: {str(e)[:80]}) → 브라우저를 통해 다시 확인합니다")
        return None


JS_HEAD = """async (u) => {
  const t0 = Date.now();
  const r = await fetch(u, {method: 'HEAD', cache: 'no-store', credentials: 'include'});
  const t1 = Date.now();
  return [t0, t1, r.headers.get('date')];
}"""


def server_offset_browser(page, samples=40):
    """브라우저(크롬/웨일)를 통해 서버 시간 확인. 보안 프로그램이 직접 접속을 막아도 동작."""
    try:
        url = page.url
        def server_second():
            t0, t1, date = page.evaluate(JS_HEAD, url)
            if not date:
                raise RuntimeError("서버가 시간 정보를 주지 않음")
            return parsedate_to_datetime(date).timestamp(), (t0 + t1) / 2000
        prev_srv, _ = server_second()
        for _ in range(samples):
            srv, local = server_second()
            if srv != prev_srv:
                return srv - local
            prev_srv = srv
            time.sleep(0.05)
        return srv - local + 0.5
    except Exception as e:
        print(f"[경고] 서버 시간 확인 실패({str(e)[:80]}). 내 PC 시계를 그대로 사용합니다.")
        print("       → 지금 바로 윈도우 시계 우클릭 → 날짜/시간 조정 → '지금 동기화'를 누르세요!")
        return 0.0


def wait_until(target_ts: float, offset: float) -> None:
    """서버 기준 target_ts가 될 때까지 대기 (마지막 구간은 촘촘하게)."""
    while True:
        remain = target_ts - (time.time() + offset)
        if remain <= 0:
            return
        if remain > 60:
            print(f"  남은 시간: {remain:,.0f}초", end="\r")
            time.sleep(30)
        elif remain > 1:
            time.sleep(remain - 0.9)
        else:
            time.sleep(0.001)


def main():
    p = argparse.ArgumentParser(description="정해진 시각에 버튼 한 번 클릭")
    p.add_argument("--url", required=True, help="버튼이 있는 페이지 주소")
    p.add_argument("--selector", required=True, help='클릭할 버튼 (CSS 선택자, 예: "#applyBtn" 또는 "text=신청하기")')
    p.add_argument("--time", required=True, help='클릭 시각 "YYYY-MM-DD HH:MM:SS[.fff]" (한국시간 등 PC 기준 현지시각)')
    p.add_argument("--early-ms", type=int, default=0, help="네트워크 지연을 고려해 몇 ms 먼저 누를지 (기본 0)")
    p.add_argument("--reload", action="store_true", help="클릭 직전 페이지 새로고침 (버튼이 정각에 생기는 사이트용)")
    p.add_argument("--profile", default=None, help="로그인 상태를 저장할 폴더")
    p.add_argument("--browser", default="chrome", choices=["chrome", "whale", "chromium"],
                   help="chrome(기본, 설치돼 있으면 구글 크롬) / whale / chromium")
    p.add_argument("--ready", default="", help='--reload와 함께: 버튼 onclick에 이 글자가 있어야 오픈된 것으로 판단 (예: eventCheck)')
    p.add_argument("--max-reload", type=int, default=30, help="--ready가 안 보일 때 최대 새로고침 횟수 (기본 30)")
    p.add_argument("--keepalive", type=float, default=240, help="기다리는 동안 몇 초마다 새로고침해 로그인 유지 (기본 240초, 0이면 끔)")
    p.add_argument("--mobile", action="store_true", help="휴대폰 화면으로 열기 (m.으로 시작하는 모바일 페이지용)")
    args = p.parse_args(sys.argv[1:] or easy_mode_args())

    print(f"\n===== 실행 {datetime.now():%Y-%m-%d %H:%M:%S} / 설정: {args.url} {args.selector} {args.time} =====")
    target = datetime.strptime(args.time, "%Y-%m-%d %H:%M:%S.%f" if "." in args.time else "%Y-%m-%d %H:%M:%S")
    target_ts = target.timestamp() - args.early_ms / 1000

    with sync_playwright() as pw:
        if args.mobile:
            opts = dict(pw.devices["iPhone 13"])
            opts.pop("default_browser_type", None)
        else:
            opts = dict(no_viewport=True)

        ctx = None
        exe = find_browser(args.browser) if args.browser in BROWSER_PATHS else None
        bname = BROWSER_NAMES.get(args.browser, "")
        if exe:
            print(f"  ({bname} 위치: {exe})")
            try:
                # 평소 쓰는 크롬/웨일과 별개인 '프로그램 전용' 창 (로그인은 이 창에 따로 저장됨)
                ctx = launch_cdp(pw, exe, args.profile or os.path.join(HERE, f"{args.browser}_profile_cdp"))
                print(f"{bname} 전용 창을 열었습니다. (평소 쓰는 {bname} 창과 별개)")
            except Exception as e:
                print(f"[안내] {bname} 창을 열지 못해 기본 브라우저로 엽니다.\n        이유: {' / '.join(str(e).splitlines()[:3])[:300]}")
        elif bname:
            print(f"[안내] {bname} 설치 위치를 찾지 못해 기본 브라우저로 엽니다.")
        if ctx is None:
            ctx = pw.chromium.launch_persistent_context(
                args.profile or os.path.join(HERE, "browser_profile"), headless=False, **opts)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        # 이벤트 페이지의 "신청하시겠습니까?" 확인창은 '확인'으로 넘기고, 결과 알림창 문구는 화면에 출력
        messages = []

        def on_dialog(d):
            messages.append(d.message)
            print(f"\n[팝업] {d.message}")
            try:
                d.accept()
            except Exception:
                pass
        page.on("dialog", on_dialog)

        page.goto(args.url)

        def logged_in():
            """대성마이맥 페이지의 loginChk() 안 서버 표시로 로그인 여부 판단. 모르면 None."""
            try:
                html = page.content()
            except Exception:
                return None
            if '"true" == "true"' in html:
                return False
            if '"false" == "true"' in html:
                return True
            return None

        def warn_logged_out():
            for _ in range(3):
                print("\a")
            print("!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!")
            print("!!  로그인이 풀렸습니다! 브라우저에서 다시 로그인해 주세요  !!")
            print("!!  (로그인 후 이벤트 페이지로 돌아오기만 하면 됩니다)        !!")
            print("!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!")

        while True:
            input("\n브라우저에서 로그인/페이지 준비를 마친 뒤 Enter를 누르세요... ")
            if logged_in() is False:
                print("\n[확인] 아직 로그인이 안 된 것 같아요. 로그인하고 이벤트 페이지로 돌아온 뒤 다시 Enter를 누르세요.")
                continue
            break
        event_url = args.url

        offset = server_offset(page.url)
        if offset is None:
            offset = server_offset_browser(page)
        print(f"서버 시계 차이: {offset:+.3f}초 (서버가 {'빠름' if offset > 0 else '느림'})")
        print(f"목표 시각: {target}  → 대기 시작")

        # 기다리는 동안 주기적으로 이벤트 페이지를 새로고침해서 로그인이 풀리지 않게 유지 (마지막은 1분 전)
        if args.keepalive > 0:
            while True:
                remain = target_ts - (time.time() + offset)
                if remain <= 180:  # 마지막 로그인 유지 새로고침은 3분 전까지 (그 뒤로는 손대지 않음)
                    break
                time.sleep(max(1.0, min(args.keepalive, remain - 180)))
                try:
                    page.goto(event_url, wait_until="domcontentloaded")
                except Exception as e:
                    print(f"\n  (로그인 유지 새로고침 실패: {str(e).splitlines()[0][:60]})")
                    continue
                state = logged_in()
                left = target_ts - (time.time() + offset)
                if state is False:
                    warn_logged_out()
                elif state is True:
                    print(f"  로그인 유지 확인 ✓  (남은 시간 {left / 60:.0f}분)        ")
                else:
                    print(f"  새로고침 완료 (남은 시간 {left / 60:.0f}분) - 브라우저에 로그인돼 있는지 눈으로도 확인하세요")

        wait_until(target_ts, offset)
        fired = time.time() + offset
        btn = page.locator(args.selector).first
        mask = btn.locator("xpath=ancestor::li[1]//*[contains(@class,'fl_mask')]")

        # 정각: 새로고침 → (마감 표시면 중단) → 진짜 신청 버튼이면 클릭 → 서버가 "아직"이라 하면 다시 새로고침/클릭
        RETRY_WORDS = ("참여 가능합니다", "오픈됩니다", "시스템 오류")
        result = "시도 횟수를 모두 썼습니다. 직접 새로고침해서 눌러 주세요."
        skip_reload = False   # 서버가 '아직'이라고 답했을 때: 새로고침 없이 같은 버튼을 다시 누름
        last_reload = 0.0
        for attempt in range(1, args.max_reload + 1):
            try:
                t_req = time.time()
                if args.reload and not skip_reload:
                    gap = 0.5 - (time.time() - last_reload)   # 새로고침 사이 최소 0.5초
                    if gap > 0:
                        time.sleep(gap)
                    t_req = last_reload = time.time()
                    # 페이지가 끝까지 다 받아질 때까지 기다리지 않음: 새 페이지가 오기 시작하면 바로 버튼을 찾음
                    page.reload(wait_until="commit", timeout=60000)
                skip_reload = False
                onclick, sold_out = "", False
                for _ in range(600):  # 버튼이 나타날 때까지 최대 30초 (새로고침 다시 안 함)
                    try:
                        if btn.count() > 0:
                            onclick = btn.get_attribute("onclick", timeout=1000) or ""
                            if not args.ready or args.ready in onclick:
                                break
                            if mask.count() > 0:
                                sold_out = True
                                break
                            # 버튼은 있는데 아직 오픈 전 버튼 → 이 페이지가 다 받아지면 판단
                            if page.evaluate("document.readyState") != "loading":
                                break
                    except Exception:
                        pass
                    time.sleep(0.05)
                if args.reload and t_req == last_reload:
                    print(f"  [{attempt}] 새로고침 → 버튼 발견 {1000 * (time.time() - t_req):.0f}ms")
                if sold_out:
                    result = "이 날짜는 '선착순 마감' 표시가 떠 있습니다."
                    break
                if args.ready and args.ready not in onclick:
                    print(f"  [{attempt}] 아직 오픈 전 페이지 → 다시 새로고침")
                    continue
                messages.clear()
                btn.click(timeout=5_000)
                for _ in range(600):  # 결과 팝업을 최대 60초 기다림 (서버가 느려도 다시 누르지 않음)
                    if messages:
                        break
                    page.wait_for_timeout(100)
                if messages and "로그인" in messages[-1]:
                    result = "로그인이 풀려 있었습니다. 휴대폰/브라우저로 바로 직접 신청하세요!"
                    break
                if messages and any(w in messages[-1] for w in RETRY_WORDS):
                    print(f"  [{attempt}] 서버가 아직 준비 전이라고 답함 → 새로고침 없이 0.5초 뒤 다시 누름")
                    time.sleep(0.5)
                    skip_reload = True
                    continue
                result = messages[-1] if messages else "클릭은 했지만 결과 팝업이 안 보였습니다. 브라우저 화면을 확인하세요."
                break
            except Exception as e:
                print(f"  [{attempt}] 문제 발생({str(e).splitlines()[0][:80]}) → 다시 시도")
                time.sleep(0.2)
        print(f"\n결과: {result}")
        done = time.time() + offset

        print(f"끝난 시각: 서버 기준 {datetime.fromtimestamp(done).strftime('%H:%M:%S.%f')[:-3]}"
              f" (대기 시작 후 {1000 * (done - fired):.0f}ms)")
        input("결과를 확인한 뒤 Enter를 누르면 브라우저가 닫힙니다... ")
        try:
            ctx.close()
        except Exception:
            pass


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        import traceback
        print(f"\n[오류가 났어요] {e}")
        traceback.print_exc(file=sys.stdout)
        print("이 창을 캡처하거나, 같은 폴더의 '클릭기록.txt'를 보여주세요.")
    input("\nEnter를 누르면 창이 닫힙니다...")

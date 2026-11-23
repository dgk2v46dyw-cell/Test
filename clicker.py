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
import subprocess
import sys
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.request import Request, urlopen

HERE = os.path.dirname(os.path.abspath(__file__))

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("처음 실행이라 필요한 프로그램을 설치합니다. 5~10분 정도 기다려 주세요. 창을 닫지 마세요!\n")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "playwright"])
    subprocess.check_call([sys.executable, "-m", "playwright", "install", "chromium"])
    print("\n설치 완료!\n")
    from playwright.sync_api import sync_playwright

EVENTS = {
    "1": dict(name="정석준의 생각 SEASON ZERO 광클 (PC, 오후 5시)",
              url="https://www.mimacstudy.com/ex/t1111/2026/1119_2/665563_indexfull.ds",
              hour="17:00:00", mobile=False),
    "2": dict(name="손승연 소노라마 교재 광클 (모바일, 오후 6시)",
              url="https://m.mimacstudy.com/mobile/ex/t1063/2026/1119/182315_indexfull.ds",
              hour="18:00:00", mobile=True),
}


def easy_mode_args():
    """옵션 없이 더블클릭했을 때: 이벤트와 날짜를 물어서 설정을 만든다."""
    print("==========================================")
    print("  대성마이맥 광클 이벤트 자동 클릭")
    print("==========================================")
    for k, ev in EVENTS.items():
        print(f"  {k}. {ev['name']}")
    while True:
        pick = input("\n이벤트 번호를 입력 후 Enter : ").strip()
        if pick in EVENTS:
            break
        print("목록에 있는 번호만 입력해 주세요.")
    ev = EVENTS[pick]
    while True:
        day = input('신청할 날짜의 "일"만 숫자로 입력 후 Enter (예: 24) : ').strip()
        if day.isdigit() and 1 <= int(day) <= 31:
            break
        print("숫자만 입력해 주세요.")
    day = int(day)
    print(f"\n[{ev['name']}] 11월 {day}일 {ev['hour'][:5]} 정각에 자동 클릭합니다.")
    print("잠시 후 열리는 브라우저에서 로그인하고, 이 창으로 돌아와 Enter를 누르세요.\n")
    args = ["--reload", "--ready", "eventCheck", "--url", ev["url"],
            "--selector", f"li:has-text('11월 {day}일') button.btn_enter",
            "--time", f"2026-11-{day:02d} {ev['hour']}"]
    return (["--mobile"] if ev["mobile"] else []) + args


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
        print(f"[경고] 서버 시간 확인 실패({e}). 내 PC 시계를 그대로 사용합니다.")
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
    p.add_argument("--profile", default=os.path.join(HERE, "browser_profile"), help="로그인 상태를 저장할 폴더")
    p.add_argument("--ready", default="", help='--reload와 함께: 버튼 onclick에 이 글자가 있어야 오픈된 것으로 판단 (예: eventCheck)')
    p.add_argument("--max-reload", type=int, default=30, help="--ready가 안 보일 때 최대 새로고침 횟수 (기본 30)")
    p.add_argument("--mobile", action="store_true", help="휴대폰 화면으로 열기 (m.으로 시작하는 모바일 페이지용)")
    args = p.parse_args(sys.argv[1:] or easy_mode_args())

    target = datetime.strptime(args.time, "%Y-%m-%d %H:%M:%S.%f" if "." in args.time else "%Y-%m-%d %H:%M:%S")
    target_ts = target.timestamp() - args.early_ms / 1000

    with sync_playwright() as pw:
        if args.mobile:
            opts = dict(pw.devices["iPhone 13"])
            opts.pop("default_browser_type", None)
            ctx = pw.chromium.launch_persistent_context(args.profile, headless=False, **opts)
        else:
            ctx = pw.chromium.launch_persistent_context(args.profile, headless=False, no_viewport=True)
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

        input("\n브라우저에서 로그인/페이지 준비를 마친 뒤 Enter를 누르세요... ")

        offset = server_offset(page.url)
        print(f"서버 시계 차이: {offset:+.3f}초 (서버가 {'빠름' if offset > 0 else '느림'})")
        print(f"목표 시각: {target}  → 대기 시작")

        wait_until(target_ts, offset)
        fired = time.time() + offset
        btn = page.locator(args.selector).first

        if args.reload:
            # 정각에 새로고침. --ready 문구가 버튼 onclick에 나타날 때까지(=서버가 오픈 상태 페이지를 줄 때까지) 몇 번 더 새로고침
            for i in range(args.max_reload):
                page.reload(wait_until="domcontentloaded")
                if not args.ready:
                    break
                onclick = btn.get_attribute("onclick", timeout=5_000) or ""
                if args.ready in onclick:
                    break
                print(f"  아직 오픈 전 페이지 ({i + 1}회차) → 다시 새로고침")
                time.sleep(0.15)
            else:
                print("오픈된 페이지를 받지 못했습니다. 직접 새로고침해서 눌러 주세요.")
                input("Enter를 누르면 종료합니다... ")
                return

        # 1회 클릭. 서버가 "아직 시간 전"(몇 ms 차이)이나 일시 오류로 답하면 잠깐 뒤 다시 누름(최대 5번)
        RETRY_WORDS = ("참여 가능합니다", "오픈됩니다", "시스템 오류")
        for attempt in range(5):
            messages.clear()
            btn.click(timeout=10_000)
            for _ in range(30):  # 결과 팝업을 최대 3초 기다림
                if messages:
                    break
                page.wait_for_timeout(100)
            if not (messages and any(w in messages[-1] for w in RETRY_WORDS)):
                break
            print("  → 서버가 아직 준비 전이라고 답함. 0.2초 뒤 다시 누릅니다.")
            page.wait_for_timeout(200)
        done = time.time() + offset

        print(f"\n클릭 완료! 서버 기준 {datetime.fromtimestamp(done).strftime('%H:%M:%S.%f')[:-3]}"
              f" (대기 시작 후 {1000 * (done - fired):.0f}ms)")
        input("결과를 확인한 뒤 Enter를 누르면 브라우저가 닫힙니다... ")
        ctx.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"\n[오류가 났어요] {e}")
        print("이 창을 캡처해서 보여주세요.")
    input("\nEnter를 누르면 창이 닫힙니다...")

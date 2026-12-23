"""로그인 없이 화면을 둘러보는 체험용 가짜 데이터."""
import asyncio
import random
from datetime import datetime, timedelta

from files import kind_of

CHATS = [(1, "생명과학 자료방", "channel"), (2, "약학 동아리", "group"), (3, "수학 스터디", "group"),
         (4, "저작권 보호 채널", "channel"), (5, "저장한 메시지", "user")]
NAMES = ["효소 반응속도 실험.mp4", "약물동태학 기초.pdf", "세포호흡 정리.hwp", "모의고사 해설.mp4", "실험 사진.jpg",
         "탐구보고서 양식.docx", "강의 녹음.m4a", "기출문제 모음.zip", "발표자료.pptx", "데이터.xlsx"]
TOPICS = {1: "일반", 2: "미적분", 3: "확률과 통계", 4: "모의고사 풀이"}  # 3번 대화방만 주제로 나뉜다
COLORS = ["#5b8a72", "#b9824f", "#55799e", "#8f6a8f", "#a35d5d"]


class Demo:
    demo, state, me = True, "ready", "체험 모드"

    def __init__(self, count=260, delay=0.05):
        rnd, self.delay, self.data = random.Random(7), delay, {}
        self.titles = {}
        for cid, _, _ in CHATS:
            when, items = datetime(2026, 12, 20, 21, 30), []
            for i in range(count if cid != 5 else 0, 0, -1):
                when -= timedelta(hours=rnd.randint(1, 20))
                stem, ext = rnd.choice(NAMES).rsplit(".", 1)
                kind = kind_of("a." + ext)
                topic = rnd.choice(list(TOPICS)) if cid == 3 else 0
                items.append(dict(
                    topic=topic, topic_name=TOPICS.get(topic, ""),
                    id=i, name=f"{stem} {rnd.randint(1, 60)}강.{ext}", kind=kind,
                    size=rnd.randint(2_000_000, 9_000_000) if kind == "video" else rnd.randint(40_000, 2_000_000),
                    date=when.strftime("%Y-%m-%d %H:%M"), caption="", protected=cid == 4,
                    duration=rnd.randint(60, 4000) if kind in ("video", "audio") else 0,
                    thumb=kind in ("video", "photo")))
            self.data[cid] = items

    async def start(self): pass
    async def stop(self): pass
    async def login(self, step, value): pass
    async def logout(self): pass

    async def chats(self):
        self.titles = {i: t for i, t, _ in CHATS}
        return [dict(id=i, title=t, kind=k) for i, t, k in CHATS]

    async def topics(self, chat):
        return [dict(id=i, title=t) for i, t in TOPICS.items()] if chat == 3 else []

    async def page(self, chat, before, limit, topic=0):
        rows = [x for x in self.data[chat]
                if (not before or x["id"] < before) and (not topic or x["topic"] == topic)][:limit]
        return rows, (rows[-1]["id"] if len(rows) == limit else 0), len(rows)

    async def items(self, chat, ids):
        wanted = set(ids)
        return [x for x in self.data[chat] if x["id"] in wanted]

    async def thumb(self, chat, msg_id):
        c = COLORS[msg_id % len(COLORS)]
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 24"><rect width="32" height="24" fill="{c}"/>'
                f'<circle cx="{msg_id % 32}" cy="22" r="12" fill="#fff" opacity=".18"/></svg>').encode()

    async def stream(self, chat, msg_id, offset):
        size = (await self.items(chat, [msg_id]))[0]["size"]
        while offset < size:
            await asyncio.sleep(self.delay)
            n = min(512 * 1024, size - offset)
            offset += n
            yield b"\0" * n

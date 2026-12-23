import asyncio
from datetime import datetime, timezone

import pytest
from aiohttp.test_utils import TestClient, TestServer
from telethon import errors
from telethon.tl import types as t

from app import make_app
from demo import Demo
from downloads import CHUNK, Downloads
from files import folder_for, kind_of, match_chat, pick_path, safe_name
from telegram import Telegram, describe

pytestmark = pytest.mark.asyncio
ITEM = dict(id=1, name="a.mp4", kind="video", size=3 * CHUNK + 10, date="2026-12-01 10:00", protected=False)
BODY = bytes(range(256)) * (ITEM["size"] // 256 + 1)
BODY = BODY[:ITEM["size"]]


class Fake:
    """fail: 몇 번째 조각에서 끊길지 순서대로."""
    def __init__(self, fail=()):
        self.fail, self.offsets = list(fail), []

    async def stream(self, chat, msg, offset):
        self.offsets.append(offset)
        stop = self.fail.pop(0) if self.fail else None
        n = 0
        while offset < len(BODY):
            if n == stop:
                raise ConnectionError("끊김")
            await asyncio.sleep(0.005)
            yield BODY[offset:offset + CHUNK]
            offset, n = offset + CHUNK, n + 1


async def finish(d):
    async with asyncio.timeout(10):
        while any(j["state"] in ("queued", "running") for j in d.jobs.values()):
            await asyncio.sleep(0.01)


async def run(fake, tmp_path, items=(ITEM,), workers=3):
    d = Downloads(fake, workers, retry_delay=0)
    d.start()
    d.add(9, "방", items, tmp_path, "type")
    await finish(d)
    await d.stop()
    return d


@pytest.mark.parametrize("bad", ["../../etc/passwd", "..\\..\\x.exe", "CON.txt", "a:b?.pdf", "...", "", "가" * 300 + ".mp4", "x. "])
async def test_safe_name(bad):
    s = safe_name(bad)
    assert s and not set(s) & set('/\\:?') and s not in (".", "..") and s[-1] not in ". "
    assert len(s.encode()) <= 160 and s.split(".")[0] != "CON"
    if bad.endswith(".mp4"):
        assert s.endswith(".mp4")


async def test_folders_and_kinds(tmp_path):
    assert folder_for(tmp_path, "../방", ITEM, "type").parent.parent == tmp_path
    assert folder_for(tmp_path, "방", ITEM, "month").name == "2026-12"
    assert (kind_of("a.HWP"), kind_of("a.egg"), kind_of("x", "video/mp4"), kind_of("a")) == ("doc", "archive", "video", "etc")


async def test_pick_path(tmp_path):
    (tmp_path / "a.pdf").write_bytes(b"123")
    assert pick_path(tmp_path, "a.pdf", 3, set()) == (tmp_path / "a.pdf", True)
    assert pick_path(tmp_path, "a.pdf", 4, set()) == (tmp_path / "a (2).pdf", False)
    assert pick_path(tmp_path, "B.pdf", 4, {str(tmp_path / "b.pdf").casefold()})[0].name == "B (2).pdf"


async def test_resume_after_disconnect(tmp_path):
    fake = Fake(fail=[2, 1])
    d = await run(fake, tmp_path)
    assert fake.offsets == [0, 2 * CHUNK, 3 * CHUNK]
    assert (tmp_path / "방/동영상/a.mp4").read_bytes() == BODY
    assert [j["state"] for j in d.jobs.values()] == ["done"]
    assert [p.name for p in (tmp_path / "방/동영상").iterdir()] == ["a.mp4"]
    again = await run(Fake(), tmp_path)
    assert [j["state"] for j in again.jobs.values()] == ["skipped"]


async def test_same_name_together_keeps_both(tmp_path):
    await run(Fake(), tmp_path, [ITEM, {**ITEM, "id": 2, "name": "A.mp4"}])
    assert len(list((tmp_path / "방/동영상").iterdir())) == 2


async def test_failure_then_retry(tmp_path):
    fake = Fake(fail=[0] * 4)
    d = Downloads(fake, 1, retry_delay=0)
    d.start()
    d.add(9, "방", [ITEM], tmp_path, "flat")
    await finish(d)
    assert d.summary()["counts"] == {"failed": 1}
    d.retry()
    await finish(d)
    assert d.summary()["counts"] == {"done": 1}
    await d.stop()


async def test_cancel_then_retry(tmp_path):
    d = Downloads(Fake(), 2, retry_delay=0)
    d.start()
    d.add(9, "방", [ITEM], tmp_path, "flat")
    while not any(j["done"] for j in d.jobs.values()):
        await asyncio.sleep(0.001)
    d.cancel()
    d.retry()
    await finish(d)
    await d.stop()
    assert (tmp_path / "방/a.mp4").read_bytes() == BODY
    assert len(list((tmp_path / "방").iterdir())) == 1


async def test_http(tmp_path):
    H = {"X-App": "telegram-files"}
    async with TestClient(TestServer(make_app(Demo(count=20, delay=0), tmp_path))) as c:
        body = dict(chat=1, title="방", ids=[1, 2, 3], root=str(tmp_path), layout="type")
        assert (await c.post("/api/download", json=body)).status == 403
        assert (await c.get("/api/status", headers={"Host": "evil.com"})).status == 403
        assert (await c.post("/api/download", json={**body, "root": "x"}, headers=H)).status == 400
        assert (await (await c.post("/api/download", json=body, headers=H)).json())["added"] == 3
        blocked = await c.post("/api/download", json={**body, "chat": 4}, headers=H)
        assert (await blocked.json())["added"] == 0  # 저장 금지 채널
        for _ in range(200):
            s = await (await c.get("/api/jobs")).json()
            if s["counts"] == {"done": 3}:
                break
            await asyncio.sleep(0.02)
        assert s["counts"] == {"done": 3}
        assert len([p for p in tmp_path.rglob("*") if p.is_file()]) == 3


async def test_match_chat():
    titles = {5: "사람", -7: "그룹", -1000000000123: "채널"}
    assert [match_chat(titles, p) for p in (5, -7, -123, -1000000000123, 123, 10**12 - 7)] == [
        5, -7, -1000000000123, -1000000000123, None, None]


async def test_grab(tmp_path):
    H = {"X-App": "telegram-files"}
    async with TestClient(TestServer(make_app(Demo(count=20, delay=0), tmp_path))) as c:
        async def grab(peer, ids, headers=H):
            r = await c.post("/api/grab", json=dict(peer=peer, ids=ids), headers=headers)
            return r.status, (await r.json() if r.content_type == "application/json" else {})
        assert (await grab(1, [3], {}))[0] == 403
        assert (await grab(1, [3, 4]))[1]["added"] == 2
        for peer, ids, word in ((4, [3], "막은"), (99, [3], "없는 대화방"), (1, [999], "받을 파일이 없")):
            status, body = await grab(peer, ids)
            assert status == 400 and word in body["error"]
        js = await (await c.get("/telegram-button.user.js")).text()
        assert f"127.0.0.1:{c.port}" in js and "__PORT__" not in js


def message(media, **kw):
    return t.Message(id=7, peer_id=t.PeerChannel(5), date=datetime(2026, 12, 1, tzinfo=timezone.utc), message="글", media=media, **kw)


def document(name=None, mime="application/pdf"):
    attrs = [t.DocumentAttributeFilename(name)] if name else []
    return t.MessageMediaDocument(document=t.Document(1, 2, b"r", datetime.now(timezone.utc), mime, 1234, 2, attrs))


PHOTO = t.MessageMediaPhoto(photo=t.Photo(1, 2, b"r", datetime.now(timezone.utc), [
    t.PhotoSize("m", 320, 200, 900), t.PhotoSizeProgressive("y", 1280, 800, [100, 5000]), t.PhotoStrippedSize("i", b"xx")], 2))


async def test_describe():
    d = describe(message(document("../요약.pdf")))
    assert (d["kind"], d["size"], d["name"], d["protected"]) == ("doc", 1234, "_요약.pdf", False)
    assert describe(message(document("a.pdf"), noforwards=True))["protected"]
    p = describe(message(PHOTO))
    assert (p["kind"], p["size"], p["name"]) == ("photo", 5000, "사진_2026-12-01_7.jpg")
    assert describe(message(None)) is None


async def test_topics(tmp_path):
    class R:
        def __init__(self, topics, messages, count): self.topics, self.messages, self.count = topics, messages, count

    def topic(i, title):
        return t.ForumTopic(i, datetime.now(timezone.utc), t.PeerChannel(5), title, 0, i * 10, 0, 0, 0, 0, 0, 0, t.PeerUser(1), None)

    def head(**kw):
        return t.MessageReplyHeader(**kw)

    msgs = [message(document(f"{n}.pdf"), reply_to=r) for n, r in [
        ("일반", None), ("일반답장", head(reply_to_msg_id=3)), ("바로", head(forum_topic=True, reply_to_msg_id=20)),
        ("답장", head(forum_topic=True, reply_to_msg_id=99, reply_to_top_id=20)), ("지워짐", head(forum_topic=True, reply_to_msg_id=77))]]
    for n, m in enumerate(msgs):
        m.id = 100 - n
    asked = []

    class Client:
        async def get_entity(self, chat): return type("E", (), dict(forum=True, noforwards=False))
        async def get_input_entity(self, chat): return t.InputPeerChannel(5, 1)
        async def __call__(self, req):
            asked.append(("topics", req.offset_topic, req.offset_id))
            return R([topic(1, "General"), topic(20, "미적분")], [], 3) if not req.offset_topic else R([topic(30, "기하")], [], 3)
        async def iter_messages(self, chat, limit, offset_id, **kw):
            asked.append(kw)
            for m in msgs:
                yield m

    tg = Telegram(tmp_path / "data")
    tg.client = Client()
    assert [x["title"] for x in await tg.topics(5)] == ["General", "미적분", "기하"]
    assert asked == [("topics", 0, 0), ("topics", 20, 200)]
    items, _, seen = await tg.page(5, 0, 500)
    assert [i["topic_name"] for i in items] == ["General", "General", "미적분", "미적분", "주제 77"] and seen == 5
    assert [i["name"] for i in (await tg.page(5, 0, 500, 1))[0]] == ["일반.pdf", "일반답장.pdf"]
    await tg.page(5, 0, 500, 20)
    assert asked[-3:] == [{}, {}, {"reply_to": 20}]
    assert folder_for(tmp_path, "방", items[2], "topic") == tmp_path / "방/미적분/문서"


async def test_expired_reference_continues(tmp_path):
    calls = []

    class Client:
        async def get_entity(self, chat): return object()
        async def get_messages(self, chat, ids): return [message(PHOTO)]
        async def iter_download(self, where, offset, **kw):
            calls.append((where.thumb_size, offset, kw["dc_id"]))
            if len(calls) == 1:
                yield b"x" * 10
                raise errors.FileReferenceExpiredError(None)
            yield b"y" * 5

    tg = Telegram(tmp_path / "data")
    tg.client = Client()
    assert b"".join([b async for b in tg.stream(5, 7, 0)]) == b"x" * 10 + b"y" * 5
    assert calls == [("y", 0, 2), ("y", 10, 2)]


async def test_start_without_api(tmp_path):
    tg = Telegram(tmp_path / "data")
    await tg.start()
    assert tg.state == "need_api"

"""다운로드 대기열: 동시에 몇 개씩 받고, 끊기면 이어받는다."""
import asyncio
import itertools
import os
from pathlib import Path

from files import folder_for, pick_path

CHUNK = 512 * 1024  # 텔레그램은 정해진 크기 단위로만 이어받을 수 있다
ACTIVE = ("queued", "running")


class Downloads:
    def __init__(self, backend, workers=3, retry_delay=2):
        self.backend, self.workers, self.retry_delay = backend, workers, retry_delay
        self.jobs, self.tasks = {}, []
        self.queue = asyncio.Queue()
        self.ids = itertools.count(1)
        self.reserved = set()

    def start(self):
        self.tasks = [asyncio.create_task(self._worker()) for _ in range(self.workers)]

    async def stop(self):
        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    def add(self, chat, title, items, root, layout):
        busy = {(j["chat"], j["msg"]) for j in self.jobs.values() if j["state"] in ACTIVE}
        added = 0
        for it in items:
            if it["protected"] or (chat, it["id"]) in busy:
                continue
            busy.add((chat, it["id"]))
            job = dict(id=next(self.ids), chat=chat, msg=it["id"], name=it["name"], size=it["size"],
                       done=0, state="queued", error="", path="",
                       folder=str(folder_for(root, title, it, layout)))
            self.jobs[job["id"]] = job
            self.queue.put_nowait(job["id"])
            added += 1
        return added

    def summary(self, limit=100):
        order = {"running": 0, "failed": 1, "queued": 2}
        jobs = list(self.jobs.values())
        counts = {}
        for j in jobs:
            counts[j["state"]] = counts.get(j["state"], 0) + 1
        live = [j for j in jobs if j["state"] != "cancelled"]
        shown = sorted(jobs, key=lambda j: (order.get(j["state"], 3), j["id"] if j["state"] in order else -j["id"]))
        return dict(counts=counts, done=sum(j["done"] for j in live), total=sum(j["size"] for j in live),
                    jobs=shown[:limit], hidden=max(0, len(shown) - limit))

    def cancel(self):
        for j in self.jobs.values():
            if j["state"] in ACTIVE:
                j["state"] = "cancelled"

    def retry(self):
        for j in self.jobs.values():
            if j["state"] in ("failed", "cancelled"):
                # 취소 직후의 작업이 아직 마무리 중일 수 있어 새 번호로 다시 넣는다
                j["state"] = "retried"
                new = {**j, "id": next(self.ids), "state": "queued", "error": "", "done": 0}
                self.jobs = {**self.jobs, new["id"]: new}
                self.queue.put_nowait(new["id"])
        self.jobs = {k: j for k, j in self.jobs.items() if j["state"] != "retried"}

    def clear(self):
        self.jobs = {k: j for k, j in self.jobs.items() if j["state"] in ACTIVE}

    async def _worker(self):
        while True:
            job_id = await self.queue.get()  # 기다리는 동안 self.jobs가 새 목록으로 바뀔 수 있다
            job = self.jobs.get(job_id)
            if not job or job["state"] != "queued":
                continue
            job["state"] = "running"
            for attempt in range(4):
                try:
                    await self._run(job)
                    break
                except OSError as e:
                    # ConnectionError·TimeoutError는 OSError의 일종이라 디스크 오류와 구분한다
                    if isinstance(e, (ConnectionError, TimeoutError)) and attempt < 3:
                        await asyncio.sleep(self.retry_delay * (attempt + 1))
                        continue
                    self._fail(job, e)
                    break
                except Exception as e:
                    self._fail(job, e)
                    break

    @staticmethod
    def _fail(job, e):
        if job["state"] == "running":
            job["state"], job["error"] = "failed", str(e) or type(e).__name__

    async def _run(self, job):
        if job["state"] != "running":
            return
        folder = Path(job["folder"])
        folder.mkdir(parents=True, exist_ok=True)
        # 메시지 번호로 이름을 지어, 이름만 같은 다른 파일의 조각과 섞이지 않게 한다
        part = folder / f".{job['chat']}_{job['msg']}.part"
        while str(part) in self.reserved:  # 방금 취소한 같은 작업이 조각을 정리할 때까지
            await asyncio.sleep(0.05)
        path, exists = pick_path(folder, job["name"], job["size"], self.reserved)
        job["path"] = str(path)
        if exists:
            job["done"], job["state"] = job["size"], "skipped"
            return
        held = {str(path).casefold(), str(part)}
        self.reserved |= held
        try:
            have = part.stat().st_size // CHUNK * CHUNK if part.exists() else 0
            if have >= job["size"]:
                have = 0
            with open(part, "r+b" if have else "wb") as f:
                f.truncate(have)
                f.seek(have)
                job["done"] = have
                stream = self.backend.stream(job["chat"], job["msg"], have)
                try:
                    async for data in stream:
                        if job["state"] != "running":
                            break
                        f.write(data)
                        job["done"] += len(data)
                finally:
                    await stream.aclose()
            if job["state"] != "running":
                part.unlink(missing_ok=True)
                return
            if job["done"] != job["size"]:
                raise ConnectionError("파일이 끝까지 오지 않았습니다")
            os.replace(part, path)
            job["state"] = "done"
        finally:
            self.reserved -= held

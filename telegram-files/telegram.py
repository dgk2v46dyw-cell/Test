"""텔레그램 연결부. 본인 계정으로 로그인해 대화방과 파일을 읽는다."""
import json
import os
import sqlite3
from pathlib import Path

from telethon import TelegramClient, errors
from telethon.tl.types import (InputPhotoFileLocation, MessageMediaDocument, MessageMediaPhoto,
                               PhotoSize, PhotoSizeProgressive)

from downloads import CHUNK
from files import kind_of, safe_name


def biggest_photo(photo):
    """원본에 가장 가까운 크기와 그 바이트 수. 목록의 마지막이 가장 크다는 보장은 없다."""
    sizes = [(s.size if isinstance(s, PhotoSize) else max(s.sizes), s.type)
             for s in photo.sizes if isinstance(s, (PhotoSize, PhotoSizeProgressive))]
    return max(sizes, default=(0, ""))


def location(msg):
    if not msg.photo:
        return msg.media, None
    p = msg.photo
    return InputPhotoFileLocation(p.id, p.access_hash, p.file_reference, biggest_photo(p)[1]), p.dc_id


class UserError(Exception):
    """화면에 그대로 보여줄 오류."""


def describe(msg, chat_protected=False):
    """메시지에 저장할 만한 파일이 있으면 요약 정보를, 없으면 None을 돌려준다."""
    media = msg.media
    if not isinstance(media, (MessageMediaDocument, MessageMediaPhoto)) or not msg.file:
        return None  # 글, 링크 미리보기 등
    if msg.sticker or getattr(media, "ttl_seconds", None):
        return None  # 스티커, 자동 삭제 미디어
    when = msg.date.astimezone()
    name, mime = msg.file.name, msg.file.mime_type or ""
    if msg.photo:
        kind = "photo"
    elif msg.video or msg.gif or msg.video_note:
        kind = "video"
    elif msg.audio or msg.voice:
        kind = "audio"
    else:
        kind = kind_of(name or "", mime)
    if not name:
        label = {"photo": "사진", "video": "동영상", "audio": "음성"}.get(kind, "파일")
        name = f"{label}_{when:%Y-%m-%d}_{msg.id}{msg.file.ext or ''}"
    return dict(
        id=msg.id, name=safe_name(name), kind=kind, size=biggest_photo(msg.photo)[0] if msg.photo else msg.file.size or 0,
        date=when.strftime("%Y-%m-%d %H:%M"), caption=(msg.message or "")[:300],
        duration=int(msg.file.duration or 0),
        thumb=bool(msg.photo or getattr(msg.document, "thumbs", None)),
        protected=bool(chat_protected or getattr(msg, "noforwards", False)),
    )


class Telegram:
    demo = False

    def __init__(self, data_dir):
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)  # 로그인 정보가 들어 있는 폴더
        self.config = self.dir / "api.json"
        self.client, self.state, self.phone, self.me = None, "need_api", None, ""
        self.cache, self.titles = {}, {}

    async def start(self):
        if not self.config.exists():
            self.state = "need_api"
            return
        api = json.loads(self.config.read_text())
        try:
            self.client = TelegramClient(str(self.dir / "telegram"), api["id"], api["hash"],
                                         flood_sleep_threshold=300)
            await self.client.connect()
            await self._refresh_state()
        except sqlite3.OperationalError:
            raise UserError("앱이 이미 실행 중입니다. 다른 창을 닫고 다시 시작하세요.")

    async def _refresh_state(self):
        if await self.client.is_user_authorized():
            me = await self.client.get_me()
            self.me = " ".join(filter(None, [me.first_name, me.last_name]))
            self.state = "ready"
        else:
            self.state = "need_phone"

    async def stop(self):
        if self.client:
            await self.client.disconnect()
            self.client = None

    async def login(self, step, value):
        try:
            if step == "api":
                if not str(value.get("id", "")).strip().isdigit() or not value.get("hash", "").strip():
                    raise UserError("api_id는 숫자, api_hash는 영문·숫자 문자열입니다.")
                await self.stop()
                self.config.write_text(json.dumps({"id": int(value["id"]), "hash": value["hash"].strip()}))
                await self.start()
            elif step == "reset":
                await self.stop()
                self.config.unlink(missing_ok=True)
                self.state = "need_api"
            elif not self.client:
                raise UserError("먼저 api_id와 api_hash를 입력하세요.")
            elif step == "phone":
                self.phone = value.strip()
                await self.client.send_code_request(self.phone)
                self.state = "need_code"
            elif step == "code":
                await self.client.sign_in(self.phone, value.strip())
                await self._refresh_state()
            elif step == "password":
                await self.client.sign_in(password=value)
                await self._refresh_state()
        except errors.SessionPasswordNeededError:
            self.state = "need_password"
        except errors.ApiIdInvalidError:
            self.state = "need_api"
            raise UserError("api_id와 api_hash가 맞지 않습니다. 다시 확인하세요.")
        except errors.PhoneNumberInvalidError:
            raise UserError("전화번호 형식이 맞지 않습니다. 예: +821012345678")
        except errors.PhoneCodeInvalidError:
            raise UserError("인증 코드가 틀렸습니다.")
        except errors.PhoneCodeExpiredError:
            self.state = "need_phone"
            raise UserError("인증 코드가 만료됐습니다. 코드를 다시 받으세요.")
        except errors.PasswordHashInvalidError:
            raise UserError("2단계 인증 비밀번호가 틀렸습니다.")
        except errors.FloodWaitError as e:
            raise UserError(f"시도가 너무 많았습니다. {e.seconds // 60 + 1}분 뒤에 다시 하세요.")

    async def logout(self):
        if self.client:
            await self.client.log_out()
        self.client, self.cache, self.titles, self.me = None, {}, {}, ""
        await self.start()

    async def chats(self):
        out = []
        async for d in self.client.iter_dialogs():
            kind = "channel" if d.is_channel and not d.is_group else "group" if d.is_group else "user"
            out.append(dict(id=d.id, title=d.name or "이름 없음", kind=kind))
        self.titles = {c["id"]: c["title"] for c in out}
        return out

    async def page(self, chat, before, limit):
        """before번보다 오래된 메시지 limit개를 훑는다. (파일 목록, 다음 시작점, 훑은 개수)"""
        protected = bool(getattr(await self.client.get_entity(chat), "noforwards", False))
        items, last, seen = [], 0, 0
        async for msg in self.client.iter_messages(chat, limit=limit, offset_id=before):
            seen, last = seen + 1, msg.id
            item = describe(msg, protected)
            if item:
                self.cache[chat, msg.id] = msg, item
                items.append(item)
        return items, (last if seen == limit else 0), seen

    async def items(self, chat, ids):
        missing = [i for i in ids if (chat, i) not in self.cache]
        if missing:
            await self._reload(chat, missing)
        return [self.cache[chat, i][1] for i in ids if (chat, i) in self.cache]

    async def _reload(self, chat, ids):
        protected = bool(getattr(await self.client.get_entity(chat), "noforwards", False))
        for i in ids:
            self.cache.pop((chat, i), None)
        for msg in await self.client.get_messages(chat, ids=ids):
            item = msg and describe(msg, protected)
            if item:
                self.cache[chat, msg.id] = msg, item

    async def _message(self, chat, msg_id, fresh=False):
        if fresh or (chat, msg_id) not in self.cache:
            await self._reload(chat, [msg_id])
        if (chat, msg_id) not in self.cache:
            raise UserError("텔레그램에서 삭제된 파일입니다")
        return self.cache[chat, msg_id][0]

    async def thumb(self, chat, msg_id):
        msg = await self._message(chat, msg_id)
        sizes = msg.photo.sizes if msg.photo else getattr(msg.document, "thumbs", None) or []
        types = [s.type for s in sizes]
        pick = next((t for t in ("m", "s", "x") if t in types), None)
        return await self.client.download_media(msg, bytes, thumb=pick) if pick else None

    async def stream(self, chat, msg_id, offset):
        msg, renewed = await self._message(chat, msg_id), False
        while True:
            try:
                where, dc = location(msg)
                size = self.cache[chat, msg_id][1]["size"]
                async for data in self.client.iter_download(
                        where, offset=offset, request_size=CHUNK, file_size=size, dc_id=dc):
                    offset, renewed = offset + len(data), False
                    yield bytes(data)
                return
            except (errors.FileReferenceExpiredError, errors.FileReferenceInvalidError):
                # 파일 주소는 몇 시간 뒤 만료된다. 새로 받아 그 자리부터 계속한다.
                if renewed:
                    raise
                msg, renewed = await self._message(chat, msg_id, fresh=True), True

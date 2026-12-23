"""텔레그램 파일 정리함. 실행하면 브라우저가 열린다. 내 컴퓨터에서만 접속된다."""
import argparse
import asyncio
import logging
import os
import subprocess
import sys
import tempfile
import webbrowser
from pathlib import Path

from aiohttp import web

from downloads import Downloads
from files import match_chat
from telegram import Telegram, UserError

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = Path.home() / "Downloads" / "텔레그램"
LAYOUTS = ("type", "topic", "month", "flat")
BACKEND, DOWNLOADS, THUMBS = web.AppKey("backend"), web.AppKey("downloads"), web.AppKey("thumbs")
STATE = web.AppKey("state")
routes = web.RouteTableDef()


@web.middleware
async def guard(request, handler):
    # 다른 웹사이트가 이 앱을 몰래 조종하지 못하게 막는다
    host = request.host.rsplit(":", 1)[0]
    if host not in ("127.0.0.1", "localhost"):
        raise web.HTTPForbidden()
    if request.method == "POST" and request.headers.get("X-App") != "telegram-files":
        raise web.HTTPForbidden()
    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except UserError as e:
        return web.json_response({"error": str(e)}, status=400)
    except Exception as e:
        logging.exception("요청 처리 실패: %s", request.path)
        return web.json_response({"error": f"문제가 생겼습니다: {e or type(e).__name__}"}, status=500)


@routes.get("/")
async def index(request):
    return web.FileResponse(HERE / "index.html", headers={"Cache-Control": "no-cache"})


@routes.get("/api/status")
async def status(request):
    b = request.app[BACKEND]
    return web.json_response(dict(state=b.state, me=b.me, demo=b.demo, root=str(request.app[STATE]["root"])))


@routes.post("/api/login")
async def login(request):
    body = await request.json()
    await request.app[BACKEND].login(body["step"], body.get("value", ""))
    return await status(request)


@routes.post("/api/logout")
async def logout(request):
    request.app[DOWNLOADS].cancel()
    await request.app[BACKEND].logout()
    return await status(request)


@routes.get("/api/chats")
async def chats(request):
    return web.json_response(await request.app[BACKEND].chats())


@routes.get("/api/topics")
async def topics(request):
    return web.json_response(await request.app[BACKEND].topics(int(request.query["chat"])))


@routes.get("/api/files")
async def files(request):
    q = request.query
    items, nxt, seen = await request.app[BACKEND].page(
        int(q["chat"]), int(q.get("before", 0)), 500, int(q.get("topic", 0)))
    return web.json_response(dict(items=items, next=nxt, seen=seen))


@routes.get("/api/thumb")
async def thumb(request):
    async with request.app[THUMBS]:
        data = await request.app[BACKEND].thumb(int(request.query["chat"]), int(request.query["id"]))
    if not data:
        raise web.HTTPNotFound()
    kind = "image/svg+xml" if request.app[BACKEND].demo else "image/jpeg"
    return web.Response(body=data, content_type=kind, headers={"Cache-Control": "private, max-age=86400"})


@routes.post("/api/download")
async def download(request):
    body = await request.json()
    root = Path(body["root"].strip()).expanduser()
    if not root.is_absolute():
        raise UserError("저장 폴더는 전체 경로로 적어 주세요. 예: C:\\Users\\이름\\Downloads")
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise UserError(f"저장 폴더를 만들 수 없습니다: {e.strerror}")
    if body["layout"] not in LAYOUTS:
        raise UserError("알 수 없는 정리 방식입니다.")
    items = await request.app[BACKEND].items(body["chat"], body["ids"])
    request.app[STATE].update(root=root, layout=body["layout"])
    added = request.app[DOWNLOADS].add(body["chat"], body["title"], items, root, body["layout"])
    return web.json_response(dict(added=added, asked=len(body["ids"])))


@routes.get("/telegram-button.user.js")
async def button_script(request):
    port = request.transport.get_extra_info("sockname")[1]
    text = (HERE / "telegram-button.user.js").read_text(encoding="utf-8").replace("__PORT__", str(port))
    return web.Response(text=text, content_type="text/javascript", headers={"Cache-Control": "no-cache"})


@routes.post("/api/grab")
async def grab(request):
    """텔레그램 웹에 붙인 버튼에서 온 요청. 마지막에 쓴 폴더와 정리 방식을 따른다."""
    body = await request.json()
    b, state = request.app[BACKEND], request.app[STATE]
    if b.state != "ready":
        raise UserError("정리함 앱에서 먼저 로그인하세요.")
    chat = match_chat(b.titles, int(body["peer"]))
    if chat is None:
        await b.chats()  # 새로 들어간 대화방일 수 있다
        chat = match_chat(b.titles, int(body["peer"]))
    if chat is None:
        raise UserError("정리함에 로그인한 계정에는 없는 대화방입니다.")
    items = await b.items(chat, [int(i) for i in body["ids"][:100]])
    if not items:
        raise UserError("이 메시지에는 받을 파일이 없습니다.")
    allowed = [i for i in items if not i["protected"]]
    if not allowed:
        raise UserError("채널에서 저장을 막은 파일이라 받을 수 없습니다.")
    added = request.app[DOWNLOADS].add(chat, b.titles[chat], allowed, state["root"], state["layout"])
    if not added:
        raise UserError("이미 받고 있는 파일입니다.")
    return web.json_response(dict(added=added, name=allowed[0]["name"]))


@routes.get("/api/jobs")
async def jobs(request):
    return web.json_response(request.app[DOWNLOADS].summary())


@routes.post("/api/jobs/{action:cancel|retry|clear}")
async def job_action(request):
    getattr(request.app[DOWNLOADS], request.match_info["action"])()
    return await jobs(request)


@routes.post("/api/open")
async def open_folder(request):
    root = request.app[STATE]["root"]
    if not root.is_dir():
        raise UserError("아직 받은 파일이 없습니다.")
    try:
        if sys.platform == "win32":
            os.startfile(root)
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(root)])
    except OSError:
        raise UserError(f"폴더를 열 수 없습니다. 직접 여세요: {root}")
    return web.json_response({})


def make_app(backend, root=DEFAULT_ROOT):
    app = web.Application(middlewares=[guard], client_max_size=8 * 2**20)
    app[BACKEND], app[STATE] = backend, {"root": Path(root), "layout": "type"}
    app.add_routes(routes)

    async def lifespan(app):
        app[THUMBS] = asyncio.Semaphore(4)
        app[DOWNLOADS] = Downloads(backend)
        await backend.start()
        app[DOWNLOADS].start()
        yield
        await app[DOWNLOADS].stop()
        await backend.stop()

    app.cleanup_ctx.append(lifespan)
    return app


async def serve(app, port, browser):
    runner = web.AppRunner(app, access_log=None)
    try:
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", port).start()
        url = f"http://127.0.0.1:{port}"
        print(f"텔레그램 파일 정리함: {url}\n끝내려면 이 창에서 Ctrl+C를 누르세요.")
        if browser:
            webbrowser.open(url)
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()


def main():
    p = argparse.ArgumentParser(description="텔레그램 파일 정리함")
    p.add_argument("--demo", action="store_true", help="로그인 없이 가짜 데이터로 체험")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    a = p.parse_args()
    if a.demo:
        from demo import Demo
        app = make_app(Demo(), Path(tempfile.gettempdir()) / "텔레그램-체험")
    else:
        app = make_app(Telegram(HERE / "data"))
    try:
        asyncio.run(serve(app, a.port, not a.no_browser))
    except KeyboardInterrupt:
        pass
    except UserError as e:
        sys.exit(str(e))
    except ConnectionError:
        sys.exit("텔레그램에 연결하지 못했습니다. 인터넷 연결을 확인하세요.")
    except OSError as e:
        sys.exit(f"시작하지 못했습니다: {e}\n앱이 이미 켜져 있다면 --port 8766 처럼 다른 번호를 쓰세요.")


if __name__ == "__main__":
    main()

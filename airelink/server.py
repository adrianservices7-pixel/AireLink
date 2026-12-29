import asyncio
import secrets

from aiohttp import web

PAGE = """<!doctype html><html lang=es><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>AireLink</title><style>body{font:18px system-ui;color:#eef5ff;background:#10131a;text-align:center;margin:15vh auto;max-width:400px}button{width:88%;padding:20px;margin:8px;font:inherit;color:white;border:none;background:#2563eb;border-radius:16px}button:last-of-type{background:#bb3045}</style>
<h1>AireLink</h1><p>Control de la sesión</p><button onclick="act('next')">Siguiente</button><button onclick="act('stop')">Detener transmisión</button><p id="msg"></p><script>
async function act(cmd){try{const res=await fetch(location.pathname+'/'+cmd,{method:'POST',headers:{'X-AireLink':'1'}});msg.textContent=res.ok?await res.text():'Sesión cerrada'}catch{msg.textContent='Sesión cerrada o sin conexión'}}
</script></html>"""


class Portal:
    def __init__(self, ip, hosts, control=None):
        self.ip = ip
        self.hosts = set(hosts)
        self.control = control
        self.media = "/" + secrets.token_urlsafe(24)
        self.remote = "/" + secrets.token_urlsafe(24)
        self.clients = set()
        self.active = False
        self.opened = set()
        self.path = None
        self.mime = ""
        self.runner = None

    async def start(self):
        app = web.Application(client_max_size=1024)
        app.router.add_route("*", "/{path:.*}", self.serve)
        self.runner = web.AppRunner(app, access_log=None, shutdown_timeout=0.3)
        await self.runner.setup()
        site = web.TCPSite(self.runner, self.ip, 0)
        await site.start()
        self.base = f"http://{self.ip}:{self.runner.addresses[0][1]}"
        self.active = True

    async def close(self):
        self.active = False
        for q in tuple(self.clients):
            if q.full():
                q.get_nowait()
            q.put_nowait(None)
        if self.runner:
            await self.runner.cleanup()

    def feed(self, data):
        for q in tuple(self.clients):
            if q.full():
                q.get_nowait()
            q.put_nowait(data)

    async def serve(self, r):
        if not self.active:
            raise web.HTTPGone()
        if self.control:
            if r.path == self.remote and r.method == "GET":
                return web.Response(
                    text=PAGE,
                    content_type="text/html",
                    headers={
                        "Referrer-Policy": "no-referrer",
                        "Cache-Control": "no-store",
                        "X-Frame-Options": "DENY",
                    },
                )
            for cmd in ("next", "stop"):
                if (
                    r.path == self.remote + "/" + cmd
                    and r.method == "POST"
                    and r.headers.get("X-AireLink") == "1"
                ):
                    asyncio.get_running_loop().call_later(0.15, self.control, cmd)
                    return web.Response(text="Orden enviada")
        if r.remote not in self.hosts or not r.path.startswith(self.media + "/"):
            raise web.HTTPNotFound()
        name = r.path[len(self.media) + 1 :]
        headers = {
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Range, Content-Type, Accept-Encoding, Origin",
            "Access-Control-Allow-Methods": "GET,HEAD,OPTIONS",
            "Access-Control-Expose-Headers": "Content-Length,Content-Range",
            "Cache-Control": "no-store",
        }
        if r.method == "OPTIONS":
            return web.Response(headers=headers)
        if r.method not in ("GET", "HEAD"):
            raise web.HTTPForbidden()
        if name == "audio.mp3" and self.mime == "audio/mpeg" and not self.path:
            response = web.StreamResponse(
                headers={**headers, "Content-Type": self.mime}
            )
            await response.prepare(r)
            if r.method == "HEAD":
                return response
            self.opened.add(r.remote)
            q = asyncio.Queue(24)
            self.clients.add(q)
            try:
                while self.active:
                    data = await q.get()
                    if not data:
                        break
                    await response.write(data)
            except ConnectionError:
                pass
            finally:
                self.clients.discard(q)
            return response
        if self.path and name == self.filename:
            path = self.path
            mime = self.mime
        else:
            raise web.HTTPNotFound()
        if not path.is_file():
            raise web.HTTPNotFound()
        self.opened.add(r.remote)
        headers["Content-Type"] = mime
        return web.FileResponse(path, headers=headers)

    @property
    def filename(self):
        if self.path:
            return "media" + self.path.suffix.lower()
        return "audio.mp3"

    @property
    def url(self):
        return self.base + self.media + "/" + self.filename

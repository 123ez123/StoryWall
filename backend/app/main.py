from __future__ import annotations

import threading
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.config import Settings, load_settings
from app.errors import AppError
from app.migrate import upgrade
from app.runtime import Runtime
from app.routers.http import router
from app.services.jobs import requeue_interrupted, worker_loop
from app.services.seed import ensure_seed


SAFE = {"GET", "HEAD", "OPTIONS"}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    if settings.transcriber == "fixture" and settings.env != "test":
        raise RuntimeError("拒绝在非测试环境启用夹具转写")
    upgrade(settings.db_path)
    runtime = Runtime(settings)
    with runtime.factory() as db:
        ensure_seed(db)
        requeue_interrupted(db)
        db.commit()

    app = FastAPI(title="StoryWall", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.runtime = runtime
    app.state.settings = settings
    stop = threading.Event()
    app.state.stop_worker = stop

    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = request.headers.get("host", "")
        hostname = host.split(":")[0].strip("[]")
        if hostname not in settings.allowed_host_set:
            return JSONResponse(status_code=400, content={"detail": {"code": "bad_host", "message": "Host 不被允许"}})
        if request.url.path.startswith("/api") and request.method not in SAFE:
            origin = request.headers.get("origin")
            if origin not in settings.allowed_origin_set:
                return JSONResponse(status_code=403, content={"detail": {"code": "bad_origin", "message": "Origin 不被允许"}})
            length = request.headers.get("content-length")
            limit = settings.import_max_bytes if request.url.path.startswith("/api/import") else 2 * 1024 * 1024
            if request.url.path.startswith("/api/clips/upload"):
                limit = settings.upload_max_bytes + 1024 * 1024
            if length and length.isdigit() and int(length) > limit:
                return JSONResponse(status_code=413, content={"detail": {"code": "too_large", "message": "请求体超过限制"}})
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; media-src 'self' blob:; frame-ancestors 'none'"
        return response

    @app.exception_handler(AppError)
    async def app_error(_request: Request, exc: AppError):
        return JSONResponse(status_code=exc.status, content={"detail": exc.detail()})

    app.include_router(router)

    static_dir = settings.static_dir
    if static_dir is None:
        candidate = Path(__file__).resolve().parents[2] / "frontend" / "dist"
        if candidate.exists():
            static_dir = candidate
    if static_dir and Path(static_dir).exists():
        app.mount("/", Spa(directory=str(static_dir), html=True), name="spa")

    @app.on_event("startup")
    def _start_worker() -> None:
        if not settings.enable_worker:
            return
        thread = threading.Thread(target=worker_loop, args=(runtime.factory, settings, stop), name="storywall-asr", daemon=True)
        thread.start()
        app.state.worker = thread

    @app.on_event("shutdown")
    def _stop_worker() -> None:
        stop.set()
        runtime.dispose()

    return app


class Spa(StaticFiles):
    async def get_response(self, path: str, scope):
        try:
            response = await super().get_response(path, scope)
        except Exception:
            response = None
        if response is None or getattr(response, "status_code", 200) == 404:
            index = Path(self.directory) / "index.html"
            if index.exists() and path != "index.html":
                return FileResponse(index)
        return response

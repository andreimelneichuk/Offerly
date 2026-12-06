import os
import logging
import sqlite3
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from src.core.paths import get_bundle_dir
from src.db import database
from src.db.connection import format_db_error
from src.api.security import API_TOKEN, local_only_middleware
from src.clients.base import CaptchaRequiredError, SessionExpiredError
from src.clients.browser import BrowserBusyError
from src.clients.llm import QuotaExceededError
from src.api.routes import (
    auth_router,
    settings_router,
    vacancies_router,
    pipeline_router,
    platform_router,
    telegram_router,
)

logger = logging.getLogger("HHWebServer")

def create_app() -> FastAPI:
    """Создает и настраивает экземпляр FastAPI приложения."""
    app = FastAPI(
        title="HeadHunter Job Applier Dashboard",
        description="Модульный ассистент поиска и авто-откликов для hh.ru",
        version="2.7.0"
    )

    # Инициализация базы данных
    database.init_db()

    # Только локальные запросы с токеном приложения (CORS намеренно не включаем:
    # фронтенд работает с того же origin, а сторонним сайтам доступ не нужен)
    app.middleware("http")(local_only_middleware)

    @app.exception_handler(BrowserBusyError)
    async def browser_busy_handler(request, exc: BrowserBusyError):
        return JSONResponse(status_code=409, content={"detail": str(exc), "message": str(exc)})

    @app.exception_handler(SessionExpiredError)
    async def session_expired_handler(request, exc: SessionExpiredError):
        msg = str(exc) or "Сессия площадки истекла — войдите заново через кнопку входа."
        return JSONResponse(status_code=401, content={"detail": msg, "message": msg})

    @app.exception_handler(CaptchaRequiredError)
    async def captcha_required_handler(request, exc: CaptchaRequiredError):
        msg = str(exc) or "Площадка запросила проверку (капчу) — откройте сайт в браузере и пройдите проверку."
        return JSONResponse(status_code=429, content={"detail": msg, "message": msg})

    @app.exception_handler(QuotaExceededError)
    async def quota_exceeded_handler(request, exc: QuotaExceededError):
        msg = str(exc) or "Все настроенные ИИ-провайдеры сейчас недоступны или исчерпали лимит."
        return JSONResponse(status_code=503, content={"detail": msg, "message": msg})

    @app.exception_handler(sqlite3.Error)
    async def sqlite_error_handler(request, exc: sqlite3.Error):
        logging.getLogger("API").exception(f"Ошибка БД на {request.method} {request.url.path}: {exc}")
        status_code, message = format_db_error(exc)
        return JSONResponse(status_code=status_code, content={"detail": message, "message": message})

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request, exc: Exception):
        # Без этого необработанная ошибка уходит текстом "Internal Server Error", фронт не может
        # разобрать JSON и показывает «Сетевая ошибка» вместо настоящей причины
        logging.getLogger("API").exception(f"Необработанная ошибка {request.method} {request.url.path}: {exc}")
        message = str(exc) or exc.__class__.__name__
        return JSONResponse(status_code=500, content={"detail": message, "message": message})

    # Подключение роутеров
    app.include_router(auth_router)
    app.include_router(settings_router)
    app.include_router(vacancies_router)
    app.include_router(pipeline_router)
    app.include_router(platform_router)
    app.include_router(telegram_router)

    # Статические файлы фронтенда
    static_dir = os.path.join(get_bundle_dir(), "static")
    if not os.path.exists(static_dir):
        os.makedirs(static_dir, exist_ok=True)

    @app.get("/")
    def read_root():
        """Главная страница веб-интерфейса."""
        index_path = os.path.join(static_dir, "index.html")
        if os.path.exists(index_path):
            with open(index_path, "r", encoding="utf-8") as f:
                html = f.read()
            token_meta = f'<meta name="app-token" content="{API_TOKEN}">'
            html = html.replace("<head>", f"<head>\n    {token_meta}", 1)
            return HTMLResponse(html, headers={"Cache-Control": "no-store"})
        return {"message": "HH AI Applier API is running. UI not found in static/"}

    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    return app

app = create_app()

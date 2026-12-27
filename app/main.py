import logging
import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from app.api.auth import router as auth_router
from app.api.health import router as health_router
from app.api.images import router as image_router
from app.api.items import router as item_router
from app.api.orders import router as order_router
from app.api.payments import router as payment_router
from app.api.profiles import router as profile_router
from app.api.reservations import router as reservation_router
from app.api.seller import router as seller_router
from app.core.config import settings
from app.utils.logger import setup_logging

setup_logging(settings.LOG_LEVEL)
log = logging.getLogger("reservex.http")

app = FastAPI(
    title="Mantel API",
    version="1.0.0",
    description="Mantel: a marketplace for one-of-a-kind home pieces, with time-limited holds and safe checkout.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class RequestLogMiddleware:
    """Logs method, path, status and duration for every request.

    Written as plain ASGI rather than with @app.middleware("http"): that decorator wraps every
    response in an extra streaming layer, which adds overhead under heavy load.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        start = time.perf_counter()
        status_holder = {"code": 500}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status_holder["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            log.info("request", extra={"method": scope["method"], "path": scope["path"],
                                       "status": status_holder["code"],
                                       "ms": round((time.perf_counter() - start) * 1000, 1)})


app.add_middleware(RequestLogMiddleware)


@app.exception_handler(IntegrityError)
async def integrity_error_handler(request: Request, exc: IntegrityError):
    # A database rule (unique, foreign key...) said no. That's a conflict, not a server crash.
    log.warning("integrity error on %s: %s", request.url.path, exc.orig)
    return JSONResponse(status_code=409, content={"detail": "That conflicts with existing data."})


for router in (health_router, auth_router, profile_router, item_router, reservation_router, order_router,
               payment_router, seller_router, image_router):
    app.include_router(router)


@app.get("/", tags=["Health"])
def root():
    return {"message": "Welcome to the Mantel API", "docs": "/docs"}

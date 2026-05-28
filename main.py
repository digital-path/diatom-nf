from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.router import register_routers
from app.core.exceptions import register_exception_handlers
from app.db.init_db import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    # await init_db()
    yield


app = FastAPI(
    title="Diatom NF", version="0.1.0", description="Diatom NF API", lifespan=lifespan
)


app.mount("/static", StaticFiles(directory="app/static"), name="static")

register_routers(app)
register_exception_handlers(app)

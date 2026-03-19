from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from src.app.api.router import register_routers

app = FastAPI(title="Diatom NF", version="0.1.0", description="Diatom NF API")


app.mount("/static", StaticFiles(directory="src/app/static"), name="static")

register_routers(app)

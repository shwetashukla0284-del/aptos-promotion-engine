from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.routes import admin_rules, diagnostics, intelligence, quotes, returns
from app.db.session import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="P3 - Promotion and Pricing Engine", lifespan=lifespan)

app.include_router(quotes.router)
app.include_router(returns.router)
app.include_router(admin_rules.router)
app.include_router(diagnostics.router)
app.include_router(intelligence.router)

app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.get("/health")
def health():
    return {"status": "ok"}

"""
FastAPI entry point. Two responsibilities:
  1. Receive Telegram webhook POSTs at /webhook/<secret>, route to agent
  2. Start the APScheduler on app startup (morning brief, heartbeat, etc.)
"""

from __future__ import annotations
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Request, HTTPException
from fastapi.concurrency import run_in_threadpool

from .agent import run_agent
from .config import settings
from .dashboard import router as dashboard_router
from .db import init_db, log_message
from .prompts import build_system_prompt
from .scheduler import start_scheduler, shutdown_scheduler
from .tool_schemas import ALL_CUSTOM_TOOLS
from .tools.telegram import send as telegram_send
from .vault import VaultManager

logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("Starting donna")
    init_db()
    vault = VaultManager(settings.vault_path)
    vault.ensure_initialized()
    if settings.vault_git_remote:
        vault.ensure_remote(settings.vault_git_remote)
    start_scheduler()
    yield
    # Shutdown
    logger.info("Shutting down donna")
    shutdown_scheduler()


app = FastAPI(lifespan=lifespan, title="donna")
app.include_router(dashboard_router)


@app.get("/healthz")
def health():
    return {"status": "ok", "time": datetime.now(timezone.utc).isoformat()}


@app.post("/webhook/{secret}")
async def telegram_webhook(secret: str, request: Request):
    # Path-secret check — prevents random scanners
    if secret != settings.telegram_webhook_secret:
        raise HTTPException(status_code=404)

    update = await request.json()
    message = update.get("message")
    if not message:
        return {"ok": True}

    chat_id = message.get("chat", {}).get("id")
    text = message.get("text", "")

    # Single-user enforcement
    if chat_id != settings.telegram_chat_id:
        logger.warning(f"Rejected message from unauthorized chat_id={chat_id}")
        return {"ok": True}

    if not text:
        return {"ok": True}

    # Log inbound
    log_message(direction="in", content=text)

    # Build prompt with current profile
    now = datetime.now(timezone.utc)
    system = build_system_prompt(
        vault_path=settings.vault_path,
        now_iso=now.isoformat(),
        today_iso=now.date().isoformat(),
    )

    # Run agent off the event loop — the tool loop is blocking I/O
    result = await run_in_threadpool(
        run_agent,
        user_message=text,
        system_prompt=system,
        tools=ALL_CUSTOM_TOOLS,
        model="claude-sonnet-4-6",
        capability="chat",
        enable_web_search=True,
    )

    # Send the reply
    if result.final_text.strip():
        telegram_send(text=result.final_text)

    # Log outbound
    log_message(
        direction="out",
        content=result.final_text,
        tool_calls=result.tool_calls_made,
        tokens_in=result.tokens_input_total,
        tokens_out=result.tokens_output_total,
    )

    return {"ok": True}

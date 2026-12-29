"""Background work. Each job is independent: one that fails is logged and tried again, and never stops the others."""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from ..core.config import get_settings
from ..core.database import get_sessionmaker
from .fleet import expire_stale
from .flagging import run_scan_once
from .payments import sync_from_stripe
from .retention import purge_expired

log = logging.getLogger("detechtive.maintenance")


async def _purge() -> None:
    async with get_sessionmaker()() as db:
        await purge_expired(db)


async def _expire_commands() -> None:
    async with get_sessionmaker()() as db:
        await expire_stale(db)
        await db.commit()


async def _sync_payments() -> None:
    result = await sync_from_stripe(get_sessionmaker())
    if result.customers or result.errors:
        log.info("Stripe sync: %s", result)


def jobs() -> list[tuple[str, float, float, Callable[[], Awaitable[object]]]]:
    """(name, seconds between runs, seconds before the first run, job)"""
    return [
        ("flag scan", get_settings().flag_scan_interval_seconds, 0, run_scan_once),
        ("expire kiosk commands", 60, 30, _expire_commands),
        ("record retention", 3600, 10, _purge),
        ("Stripe sync", 6 * 3600, 60, _sync_payments),
    ]


async def background_loop(stop: asyncio.Event) -> None:
    schedule = jobs()
    start = time.monotonic()
    due = [start + first for _, _, first, _ in schedule]
    while not stop.is_set():
        for i, (name, interval, _, job) in enumerate(schedule):
            if stop.is_set() or time.monotonic() < due[i]:
                continue
            try:
                await job()
            except Exception:  # noqa: BLE001 - keep every other job alive
                log.exception("background job failed: %s", name)
            due[i] = time.monotonic() + interval
        try:
            await asyncio.wait_for(stop.wait(), timeout=max(0.5, min(due) - time.monotonic()))
        except asyncio.TimeoutError:
            pass

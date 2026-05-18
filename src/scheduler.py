"""
APScheduler setup. All scheduled jobs are registered here. The actual
work is delegated to capability modules.

Times are Toronto local time (America/Toronto).
"""

from __future__ import annotations
import logging
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from .config import settings

logger = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None


def start_scheduler() -> None:
    global _scheduler
    _scheduler = BackgroundScheduler(timezone="America/Toronto")

    # Heartbeat — every 60 minutes
    if settings.enable_heartbeat:
        from .capabilities.heartbeat import run_heartbeat
        _scheduler.add_job(
            run_heartbeat,
            CronTrigger(minute=0),
            id="heartbeat",
            max_instances=1,           # Skip if previous run still in flight
            coalesce=True,
        )

    # Morning brief — daily at MORNING_BRIEF_HOUR
    if settings.enable_morning_brief:
        from .capabilities.morning_brief import run_morning_brief
        _scheduler.add_job(
            run_morning_brief,
            CronTrigger(hour=settings.morning_brief_hour, minute=0),
            id="morning_brief",
            max_instances=1,
        )

    # Inbox triage — daily at 6am (one hour before morning brief)
    _scheduler.add_job(
        lambda: __import__("src.capabilities.inbox_triage", fromlist=["run_inbox_triage"]).run_inbox_triage(),
        CronTrigger(hour=6, minute=0),
        id="inbox_triage",
        max_instances=1,
    )

    # Physio check — daily at 6:30am
    _scheduler.add_job(
        lambda: __import__("src.capabilities.physio_check", fromlist=["run_physio_check"]).run_physio_check(),
        CronTrigger(hour=6, minute=30),
        id="physio_check",
        max_instances=1,
    )

    # Nightly extraction — daily at 11pm
    if settings.enable_nightly_extraction:
        _scheduler.add_job(
            lambda: __import__("src.capabilities.nightly_extraction", fromlist=["run_nightly_extraction"]).run_nightly_extraction(),
            CronTrigger(hour=23, minute=0),
            id="nightly_extraction",
            max_instances=1,
        )

    # Weekly profile regen — Sunday 6pm. Add capability later.
    # _scheduler.add_job(..., CronTrigger(day_of_week="sun", hour=18, minute=0), id="profile_regen")

    # Vault git push — every 60 seconds (only commits if dirty)
    from .vault import VaultManager
    vault = VaultManager(settings.vault_path)
    _scheduler.add_job(
        vault.commit_and_push_if_dirty,
        IntervalTrigger(seconds=60),
        id="vault_sync",
        max_instances=1,
        coalesce=True,
    )

    _scheduler.start()
    logger.info(f"Scheduler started with {len(_scheduler.get_jobs())} jobs")


def shutdown_scheduler() -> None:
    if _scheduler:
        _scheduler.shutdown(wait=False)

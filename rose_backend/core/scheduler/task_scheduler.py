import asyncio
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from loguru import logger
from datetime import datetime, timedelta, timezone

class TaskScheduler:
    def __init__(self):
        self.scheduler = AsyncIOScheduler(timezone=timezone.utc)
        self._jobs = {}

    def start(self):
        if not self.scheduler.running:
            self.scheduler.start()
            logger.info("APScheduler started")

    def stop(self):
        if self.scheduler.running:
            self.scheduler.shutdown()
            logger.info("APScheduler stopped")

    def cancel_job(self, job_id: str):
        """Cancel a single scheduled job by ID."""
        if self.scheduler.get_job(job_id):
            self.scheduler.remove_job(job_id)
            logger.info(f"Cancelled job {job_id}")

    def cancel_entity_jobs(self, module: str, item_id: str):
        """Cancel all scheduled jobs matching a specific module and entity ID."""
        prefix = f"{module}_{item_id}_"
        prefix_loose = f"{module}_{item_id}"
        removed = 0
        for job in list(self.scheduler.get_jobs()):
            if job.id.startswith(prefix) or job.id == prefix_loose or job.id.startswith(f"{prefix_loose}_"):
                self.scheduler.remove_job(job.id)
                removed += 1
        if removed:
            logger.info(f"Cancelled {removed} jobs for {module}:{item_id}")

    def schedule_call(self, job_id: str, trigger_time: datetime, payload: dict):
        """Schedule a background proactive API call."""
        if self.scheduler.get_job(job_id):
            self.scheduler.remove_job(job_id)

        # Convert naive datetime (representing server/device wall-clock time) to UTC
        if trigger_time.tzinfo is None:
            local_tz = datetime.now().astimezone().tzinfo
            trigger_utc = trigger_time.replace(tzinfo=local_tz).astimezone(timezone.utc)
        else:
            trigger_utc = trigger_time.astimezone(timezone.utc)

        now_utc = datetime.now(timezone.utc)
        if trigger_utc <= now_utc:
            logger.info(f"Skipping call {job_id}: trigger time {trigger_utc} is in the past")
            return

        self.scheduler.add_job(
            self._execute_call,
            trigger='date',
            run_date=trigger_utc,
            args=[payload],
            id=job_id
        )
        logger.info(f"Scheduled call {job_id} at {trigger_utc} UTC (fires in {(trigger_utc - now_utc).total_seconds():.1f}s)")

    def schedule_cron(self, job_id: str, hour: int, minute: int, payload: dict, timezone_info=None):
        """Schedule a daily sweeping job."""
        if self.scheduler.get_job(job_id):
            self.scheduler.remove_job(job_id)

        tz = timezone_info or datetime.now().astimezone().tzinfo
        job = self.scheduler.add_job(
            self._execute_call,
            trigger='cron',
            hour=hour,
            minute=minute,
            timezone=tz,
            args=[payload],
            id=job_id
        )
        now_local = datetime.now(tz)
        next_run = getattr(job, "next_run_time", None) or job.trigger.get_next_fire_time(None, now_local)
        fires_in = f"fires in {(next_run - now_local).total_seconds():.1f}s" if next_run else ""
        logger.info(f"Scheduled cron {job_id} at {hour:02d}:{minute:02d} daily ({tz}) -> next run: {next_run} ({fires_in})")

    async def _revalidate_payload(self, payload: dict, session=None) -> bool:
        """
        Pre-delivery revalidation against SQLite.
        Returns False if the underlying entity was completed, paid, or cancelled,
        preventing stale reminders from disturbing the user.
        """
        from models.database import AsyncSessionLocal, Task, Bill, CalendarEvent, Medication
        item_id = payload.get("item_id") or payload.get("task_id") or payload.get("med_id") or payload.get("event_id")
        p_type = str(payload.get("type", "")).lower()

        if not item_id:
            return True

        async def _check(sess):
            # 1. Task check
            if "task" in p_type:
                t = await sess.get(Task, item_id)
                if not t or t.status in ("completed", "cancelled", "done"):
                    logger.info(f"[REVALIDATION] Task {item_id} is completed or deleted. Skipping reminder.")
                    return False
                if getattr(t, "is_recurring", False):
                    today_str = datetime.now().strftime("%Y-%m-%d")
                    if today_str in (t.completed_occurrences or []):
                        logger.info(f"[REVALIDATION] Recurring task {t.title} already completed for today ({today_str}). Skipping reminder.")
                        return False
                    if today_str in (t.skipped_occurrences or []):
                        logger.info(f"[REVALIDATION] Recurring task {t.title} skipped for today ({today_str}). Skipping reminder.")
                        return False

            # 1b. Habit check
            elif "habit" in p_type:
                from models.database import Habit
                h = await sess.get(Habit, item_id)
                if not h or not getattr(h, "is_active", True) or not getattr(h, "reminders_enabled", True):
                    logger.info(f"[REVALIDATION] Habit {item_id} is disabled, inactive, or deleted. Skipping reminder.")
                    return False
                today_str = datetime.now().strftime("%Y-%m-%d")
                if today_str in (h.skipped_dates or []):
                    logger.info(f"[REVALIDATION] Habit {h.title} skipped for today ({today_str}). Skipping reminder.")
                    return False
                if today_str in (h.completed_dates or []):
                    logger.info(f"[REVALIDATION] Habit {h.title} already completed today ({today_str}). Skipping reminder.")
                    return False
                if h.days:
                    today_day = datetime.now().strftime("%A").lower()
                    scheduled = [d.strip().lower() for d in h.days.split(",")]
                    if not any(d in today_day or today_day.startswith(d[:3]) for d in scheduled):
                        logger.info(f"[REVALIDATION] Habit {h.title} not scheduled for today ({today_day}). Skipping reminder.")
                        return False

            # 2. Bill check
            elif "bill" in p_type:
                b = await sess.get(Bill, item_id)
                if not b or b.is_paid:
                    logger.info(f"[REVALIDATION] Bill {item_id} is already paid or deleted. Skipping reminder.")
                    return False

            # 3. Calendar check
            elif "calendar" in p_type:
                ev = await sess.get(CalendarEvent, item_id)
                if not ev or ev.status in ("cancelled", "deleted"):
                    logger.info(f"[REVALIDATION] CalendarEvent {item_id} is cancelled or deleted. Skipping reminder.")
                    return False

            # 4. Medication check
            elif "med" in p_type:
                from models.database import MedicationLog
                from app.intelligence.medication_schedule import is_medication_due_on
                from sqlalchemy import select
                raw_id = item_id.split("_")[0] if "_" in item_id and len(item_id) > 36 else item_id
                sched_suffix = item_id.split("_")[1] if "_" in item_id and len(item_id) > 36 else None
                sched_t = f"{sched_suffix[:2]}:{sched_suffix[2:]}" if sched_suffix and len(sched_suffix) == 4 else None

                m = await sess.get(Medication, raw_id)
                if not m or not getattr(m, "notifications_enabled", True) or not getattr(m, "is_active", True):
                    logger.info(f"[REVALIDATION] Medication {item_id} is disabled, inactive, or deleted. Skipping reminder.")
                    return False

                today_local = datetime.now().date()
                if not is_medication_due_on(m, today_local):
                    logger.info(f"[REVALIDATION] Medication {m.name} ({item_id}) is not due today ({today_local}, days={m.days}, rule={m.recurrence_rule}). Skipping reminder.")
                    return False

                # Check if dose for today was already taken
                today_start = datetime(today_local.year, today_local.month, today_local.day, 0, 0, 0)
                if sched_t:
                    log_stmt = select(MedicationLog).where(
                        MedicationLog.medication_id == raw_id,
                        MedicationLog.status == "taken",
                        MedicationLog.scheduled_time == sched_t,
                        MedicationLog.taken_at >= today_start,
                    )
                else:
                    log_stmt = select(MedicationLog).where(
                        MedicationLog.medication_id == raw_id,
                        MedicationLog.status == "taken",
                        MedicationLog.taken_at >= today_start,
                    )
                log_res = await sess.execute(log_stmt)
                if log_res.scalars().first():
                    logger.info(f"[REVALIDATION] Medication {m.name} ({item_id}) dose {sched_t or 'all'} already taken today. Skipping reminder.")
                    return False

            return True

        try:
            if session is not None:
                return await _check(session)
            async with AsyncSessionLocal() as sess:
                return await _check(sess)
        except Exception as e:
            logger.warning(f"[REVALIDATION] Check failed non-fatally: {e}")
            return True

    async def _execute_call(self, payload: dict):
        from api.websocket import manager
        from models.database import User, ReminderCall, AsyncSessionLocal
        from sqlalchemy import select

        # ── Pre-delivery validation ──────────────────────────────────────────
        is_valid = await self._revalidate_payload(payload)
        if not is_valid:
            # Update ReminderCall if one exists
            item_id = payload.get("item_id") or payload.get("task_id") or payload.get("med_id") or payload.get("event_id")
            if item_id:
                try:
                    async with AsyncSessionLocal() as session:
                        rc_stmt = select(ReminderCall).where(
                            ReminderCall.linked_entity_id == item_id,
                            ReminderCall.status == "scheduled",
                        )
                        rc = (await session.execute(rc_stmt)).scalars().first()
                        if rc:
                            rc.status = "cancelled"
                            await session.commit()
                except Exception:
                    pass
            return

        user_id = payload.get("user_id")
        if not user_id:
            logger.warning(f"[SCHEDULER] Dropping reminder execution: no user_id specified in payload {payload}")
            return

        from core.scheduler.delivery_engine import ReminderDeliveryEngine
        async with AsyncSessionLocal() as session:
            user = await session.get(User, user_id)
            if user:
                payload = ReminderDeliveryEngine.route_reminder(payload, user)

        # Do not fire if channel resolved to 'none' or reminders disabled
        if payload.get("channel") == "none":
            logger.info(f"[SCHEDULER] Skipping reminder {payload.get('item_id')}: channel is 'none'")
            return

        # Normalize item_id if missing from known alternate keys
        if not payload.get("item_id"):
            for k in ("med_id", "medication_id", "task_id", "event_id", "bill_id", "reminder_id"):
                if payload.get(k):
                    payload["item_id"] = payload[k]
                    break

        # Determine call_type: preserve voice_call for proactive/user-requested calls
        call_type = payload.get("call_type")
        if not call_type:
            p_type = str(payload.get("type", ""))
            title_lower = str(payload.get("title", "")).lower()
            if payload.get("briefing") is True or "briefing" in title_lower or "check-in" in title_lower or "checkin" in p_type:
                call_type = "check_in"
            elif "voice" in title_lower or "proactive" in title_lower:
                call_type = "voice_call"
            else:
                call_type = "reminder"
        payload["call_type"] = call_type

        logger.info(f"🔔 TRIGGERING SCHEDULED REMINDER/CALL for user {user_id}: {payload}")
        # Deliver strictly to the owner's devices
        await manager.broadcast(
            {"type": "incoming_call", "payload": payload},
            target_user_id=user_id,
        )

        # Update ReminderCall status to completed
        item_id = payload.get("item_id") or payload.get("task_id") or payload.get("med_id") or payload.get("event_id")
        if item_id:
            try:
                async with AsyncSessionLocal() as session:
                    rc_stmt = select(ReminderCall).where(
                        ReminderCall.linked_entity_id == item_id,
                        ReminderCall.status == "scheduled",
                    )
                    rc = (await session.execute(rc_stmt)).scalars().first()
                    if rc:
                        rc.status = "completed"
                        rc.actual_call_time = datetime.utcnow()
                        await session.commit()
            except Exception:
                pass

    def schedule_proactive_action(self, job_id: str, trigger_time: datetime, payload: dict):
        """Schedule a delayed proactive action (e.g. 'send this on WhatsApp in
        3 minutes'). Fires a `proactive_scheduled_action` websocket event that
        the app executes exactly like an immediate one."""
        if self.scheduler.get_job(job_id):
            self.scheduler.remove_job(job_id)
        self.scheduler.add_job(
            self._execute_proactive_action,
            trigger='date',
            run_date=trigger_time,
            args=[payload],
            id=job_id,
        )
        logger.info(f"Scheduled proactive action {job_id} at {trigger_time}")

    async def _execute_proactive_action(self, payload: dict):
        from api.websocket import manager
        logger.info(f"🔔 FIRING SCHEDULED PROACTIVE ACTION: {payload.get('intent_type')}")
        action = payload.get("action", {})
        if not action.get("type") and payload.get("action_type"):
            action = {**action, "type": payload["action_type"]}
        await manager.broadcast(
            {
                "type": "proactive_scheduled_action",
                "intent_type": payload.get("intent_type"),
                "action_type": action.get("type") or payload.get("action_type"),
                "action": action,
                "message": payload.get("message"),
                "permissions_needed": payload.get("permissions_needed", []),
                "phone": action.get("phone"),
                "contact": action.get("contact"),
                "tts_message": action.get("tts_message"),
            },
            target_user_id=payload.get("user_id"),
        )

    def schedule_unified_reminders(
        self, module: str, item_id: str, title: str, trigger_time: datetime,
        user_id: str, reminders_enabled: bool = True, call_reminders: bool = True,
        reminder_minutes: int = 5,
        reminder_channel: str | None = None,
    ):
        """Unified scheduler for Timeline elements (Tasks, Bills, Calendar, etc.)"""
        self.cancel_entity_jobs(module, item_id)

        if not user_id or not trigger_time:
            return

        channel = reminder_channel
        if not channel:
            if reminders_enabled and call_reminders:
                channel = "both"
            elif reminders_enabled:
                channel = "notification"
            elif call_reminders:
                channel = "call"
            else:
                channel = "none"

        if channel == "none":
            return
        if not reminders_enabled and not call_reminders and channel != "call":
            return

        # Normalize trigger_time to UTC
        if trigger_time.tzinfo is None:
            if module == "reminder":
                event_utc = trigger_time.replace(tzinfo=timezone.utc)
            else:
                local_tz = datetime.now().astimezone().tzinfo
                event_utc = trigger_time.replace(tzinfo=local_tz).astimezone(timezone.utc)
        else:
            event_utc = trigger_time.astimezone(timezone.utc)

        now_utc = datetime.now(timezone.utc)
        if event_utc <= now_utc:
            logger.info(f"Skipping reminder {module}_{item_id}: event time {event_utc} is already in the past")
            return

        # 1. Schedule lead-time reminder if specified and still in the future
        if reminder_minutes > 0:
            tt_lead = event_utc - timedelta(minutes=reminder_minutes)
            if tt_lead > now_utc:
                lead_job_id = f"{module}_{item_id}_{reminder_minutes}"
                lead_payload = {
                    "type": f"{module}_reminder",
                    "item_id": item_id,
                    "title": f"{title} (in {reminder_minutes}m)" if reminder_minutes > 1 else title,
                    "minutes_before": reminder_minutes,
                    "user_id": user_id,
                    "channel": channel,
                    "call_type": "reminder",
                }
                self.schedule_call(lead_job_id, tt_lead, lead_payload)

        # 2. Always schedule the on-time reminder at the exact event time
        on_time_job_id = f"{module}_{item_id}_0"
        on_time_payload = {
            "type": f"{module}_reminder",
            "item_id": item_id,
            "title": title,
            "minutes_before": 0,
            "user_id": user_id,
            "channel": channel,
            "call_type": "reminder",
        }
        self.schedule_call(on_time_job_id, event_utc, on_time_payload)

    def schedule_bill_reminders(
        self,
        bill_id: str,
        name: str,
        amount: float,
        due_date: datetime,
        user_id: str,
    ):
        """
        Multi-tier bill alert schedule per spec (Section 9):
        - 7 days before (10080 minutes)
        - 3 days before (4320 minutes)
        - On the due date (0 minutes / morning of due date)
        """
        self.cancel_entity_jobs("bill", bill_id)

        now = datetime.utcnow()
        tiers = [
            (7 * 24 * 60, "one week"),
            (3 * 24 * 60, "3 days"),
            (0, "today"),
        ]

        for minutes_before, label in tiers:
            trigger_time = due_date - timedelta(minutes=minutes_before)
            if trigger_time > now:
                job_id = f"bill_{bill_id}_{minutes_before}"
                payload = {
                    "type": "bill_reminder",
                    "item_id": bill_id,
                    "bill_id": bill_id,
                    "call_type": "reminder",
                    "title": f"💳 Bill due {label}: {name} (₹{amount:g})",
                    "bill_name": name,
                    "amount": amount,
                    "due_date": due_date.strftime("%d %B %Y"),
                    "minutes_before": minutes_before,
                    "user_id": user_id,
                    "channel": "call",
                }
                self.schedule_call(job_id, trigger_time, payload)

    def schedule_task_reminders(
        self,
        task_id: str,
        title: str,
        deadline: datetime | None,
        user_id: str | None = None,
        custom_minutes_before: int | None = None,
    ):
        """Schedule T-24h, T-1h, T-5m reminders for a task with a deadline.
        
        If custom_minutes_before is given, it is used INSTEAD OF the default
        T-5m slot so a user who says "call me 2 hours before" gets exactly that.
        """
        now = datetime.utcnow()
        if deadline:
            # Use user-specified lead time if provided, otherwise standard set.
            if custom_minutes_before is not None:
                minutes_list = [24 * 60, custom_minutes_before]
                # Always add a second "on-time" reminder only if different.
                if custom_minutes_before != 5:
                    minutes_list.append(5)
            else:
                minutes_list = [24 * 60, 60, 5]

            for minutes_before in minutes_list:
                trigger_time = deadline - timedelta(minutes=minutes_before)
                if trigger_time > now:
                    self.schedule_call(
                        job_id=f"task_{task_id}_{minutes_before}",
                        trigger_time=trigger_time,
                        payload={
                            "type": "task_reminder",
                            "task_id": task_id,
                            "item_id": task_id,
                            "call_type": "reminder",
                            "title": title,
                            "minutes_before": minutes_before,
                            "user_id": user_id,
                            "channel": "call",
                        },
                    )

    def schedule_medication_reminders(
        self,
        med_id: str,
        name: str,
        trigger_time: datetime | str,
        user_id: str | None = None,
        reminders_enabled: bool = True,
        call_reminders: bool = True,
        reminder_minutes: int = 5,
        reminder_channel: str | None = None,
    ):
        """Schedule reminders for medication with channel and lead time support."""
        self.cancel_entity_jobs("medication", med_id)
        if not user_id:
            return

        channel = reminder_channel
        if not channel:
            if reminders_enabled and call_reminders:
                channel = "both"
            elif reminders_enabled:
                channel = "notification"
            elif call_reminders:
                channel = "call"
            else:
                channel = "none"
        if channel == "none":
            return

        # Parse string time e.g. "09:00"
        now_local = datetime.now()
        if isinstance(trigger_time, str):
            try:
                parts = trigger_time.strip().split(":")
                hr, mn = int(parts[0]), int(parts[1]) if len(parts) > 1 else 0
                target_dt = datetime(now_local.year, now_local.month, now_local.day, hr, mn)
                if target_dt < now_local:
                    target_dt += timedelta(days=1)
                trigger_time = target_dt
            except Exception:
                try:
                    trigger_time = datetime.fromisoformat(trigger_time.replace("Z", "+00:00"))
                except Exception:
                    logger.error(f"Cannot parse medication trigger_time: {trigger_time}")
                    return

        tt = trigger_time - timedelta(minutes=reminder_minutes)
        job_id = f"med_{med_id}_{reminder_minutes}"
        payload = {
            "type": "medication_reminder",
            "med_id": med_id,
            "item_id": med_id,
            "medication_id": med_id,
            "title": f"Time to take {name}",
            "minutes_before": reminder_minutes,
            "user_id": user_id,
            "channel": channel,
            "call_type": "reminder",
        }
        self.schedule_call(job_id, tt, payload)

    def schedule_timeline_reminders(
        self,
        event_id: str,
        title: str,
        trigger_time: datetime,
        reminder_minutes: int,
        user_id: str | None = None,
    ):
        """Schedule T-Xm reminders for timeline event."""
        now = datetime.utcnow()
        t_time = trigger_time - timedelta(minutes=reminder_minutes)
        if t_time > now:
            self.schedule_call(
                job_id=f"timeline_{event_id}_{reminder_minutes}",
                trigger_time=t_time,
                payload={
                    "type": "timeline_reminder",
                    "event_id": event_id,
                    "item_id": event_id,
                    "call_type": "reminder",
                    "title": title,
                    "minutes_before": reminder_minutes,
                    "user_id": user_id,
                    "channel": "call",
                },
            )

    def schedule_habit_reminders(
        self,
        habit_id: str,
        title: str,
        time_str: str,
        days: str | None = None,
        user_id: str | None = None,
        reminders_enabled: bool = True,
        call_reminders: bool = True,
        reminder_minutes: int = 5,
        reminder_channel: str | None = None,
    ):
        """Schedule daily or recurring cron reminder for a Habit."""
        self.cancel_entity_jobs("habit", habit_id)
        if not user_id or not time_str or not reminders_enabled:
            return

        from app.intelligence.temporal_parser import normalize_time
        norm_t = normalize_time(time_str)
        if not norm_t:
            return
        try:
            hour, minute = map(int, norm_t.split(":"))
        except Exception:
            return

        # Lead time offset
        trigger_dt = datetime(2000, 1, 1, hour, minute) - timedelta(minutes=max(0, reminder_minutes))
        cron_hr, cron_mn = trigger_dt.hour, trigger_dt.minute

        channel = reminder_channel
        if not channel:
            if reminders_enabled and call_reminders:
                channel = "both"
            elif reminders_enabled:
                channel = "notification"
            elif call_reminders:
                channel = "call"
            else:
                channel = "none"

        job_id = f"habit_{habit_id}"
        payload = {
            "type": "habit_reminder",
            "item_id": habit_id,
            "habit_id": habit_id,
            "title": f"Habit reminder: {title}",
            "time": norm_t,
            "days": days,
            "user_id": user_id,
            "channel": channel,
            "call_type": "reminder",
        }
        self.schedule_cron(job_id=job_id, hour=cron_hr, minute=cron_mn, payload=payload)

# Singleton instance
scheduler = TaskScheduler()

from typing import Optional
from loguru import logger
from models.database import User

class ReminderDeliveryEngine:
    @staticmethod
    def route_reminder(payload: dict, user: Optional[User]) -> dict:
        """
        Determines the final delivery channel for a reminder based on user preferences.
        Quiet hours are disabled — calls are always delivered regardless of time of day.
        """
        # Respect explicit channel from item payload (notification / call / both), fallback to user preference
        explicit_channel = payload.get("channel")
        user_channel = getattr(user, "default_reminder_channel", None) if user else None
        channel = explicit_channel if explicit_channel else (user_channel or "both")

        # Quiet hours enforcement is intentionally disabled.
        # Calls and notifications are always delivered at the scheduled time.
        user_id = getattr(user, "id", payload.get("user_id", "unknown"))
        logger.debug(f"[DELIVERY_ENGINE] Routing reminder for user {user_id}: channel={channel}")

        payload["channel"] = channel
        return payload

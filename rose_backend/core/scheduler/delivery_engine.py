from datetime import datetime
from loguru import logger
from models.database import User

class ReminderDeliveryEngine:
    @staticmethod
    def route_reminder(payload: dict, user: User) -> dict:
        """
        Determines the final delivery channel for a reminder based on
        user preferences and quiet hours.
        """
        # Use local time for quiet hours check
        now_local = datetime.now()
        current_time_str = now_local.strftime("%H:%M")
        
        # Respect explicit channel from item payload (notification / call / both), fallback to user preference
        explicit_channel = payload.get("channel")
        channel = explicit_channel if explicit_channel else (user.default_reminder_channel or "both")
        
        # Check quiet hours
        in_quiet_hours = False
        start = user.quiet_hours_start or "22:00"
        end = user.quiet_hours_end or "07:00"
        
        try:
            start_hour, start_min = map(int, start.split(":"))
            end_hour, end_min = map(int, end.split(":"))
            curr_hour, curr_min = map(int, current_time_str.split(":"))
            
            start_mins = start_hour * 60 + start_min
            end_mins = end_hour * 60 + end_min
            curr_mins = curr_hour * 60 + curr_min
            
            if start_mins > end_mins:
                # Spans midnight
                if curr_mins >= start_mins or curr_mins < end_mins:
                    in_quiet_hours = True
            else:
                # Same day
                if start_mins <= curr_mins < end_mins:
                    in_quiet_hours = True
                    
        except Exception as e:
            logger.error(f"[DELIVERY_ENGINE] Error parsing quiet hours: {e}")
            
        # If quiet hours are active, downgrade call/both to silent notification
        if in_quiet_hours and channel in ("call", "both"):
            if payload.get("ignore_quiet_hours") or payload.get("title", "") == "ROSE Proactive Call":
                logger.info(f"[DELIVERY_ENGINE] Quiet hours active but call is forced (proactive/explicit). Allowing call for user {user.id}")
            else:
                logger.info(f"[DELIVERY_ENGINE] Quiet hours active ({start}-{end}). Downgrading {channel} to notification for user {user.id}")
                channel = "notification"
            
        payload["channel"] = channel
        return payload

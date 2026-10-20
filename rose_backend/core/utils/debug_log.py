"""
Backend debug logger — all events include wall-clock timestamps so the
Flutter debug output and backend terminal can be cross-referenced exactly.
"""
from loguru import logger
import sys

# Ensure timestamps are always present in backend logs.
logger.remove()
logger.add(
    sys.stderr,
    format=(
        "<green>{time:HH:mm:ss.SSS}</green> | "
        "<level>{level: <5}</level> | "
        "<level>{message}</level>"
    ),
    colorize=True,
)

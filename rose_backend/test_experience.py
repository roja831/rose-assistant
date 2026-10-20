import asyncio
from loguru import logger
from core.learning.experience_loop import ExperienceLoop

async def test_experience():
    # Simulate someone telling a preference
    raw_text = "Don't call me for assignments. Just notify me."
    ai_response = "Sure, I'll send you notifications for assignments instead of calling."
    
    logger.info("Testing Preference extraction...")
    await ExperienceLoop.process_interaction("test_user_123", raw_text, ai_response)
    
    # Simulate someone stating a fact
    raw_text_2 = "I bought a new laptop."
    ai_response_2 = "Oh, that's exciting! What kind of laptop did you get?"
    
    logger.info("Testing Fact extraction...")
    await ExperienceLoop.process_interaction("test_user_123", raw_text_2, ai_response_2)

asyncio.run(test_experience())

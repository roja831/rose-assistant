import json
from loguru import logger
from datetime import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from core.llm.provider_router import HybridLLMClient
from core.utils.json_parser import parse_json_response
from models.database import Preference, Memory, AsyncSessionLocal
from core.memory.memory_engine import save_memories_from_extraction

class ExperienceLoop:
    @staticmethod
    async def process_interaction(user_id: str, raw_text: str, ai_response: str):
        """
        Runs in the background after the chat response is sent.
        Analyzes the interaction for preferences, memories, or corrections.
        """
        if len(raw_text) < 5: return
        
        client = HybridLLMClient(default_task="extraction")
        prompt = f"""Analyze the following user message to determine if it contains a long-term user preference, a personal fact, or a behavioral correction that the AI should remember permanently.

User Message: "{raw_text}"
AI Response: "{ai_response}"

Examples of long-term preferences:
- "Don't call me for assignments. Just notify me." -> {{"type": "preference", "category": "notifications", "content": "Prefers notifications over calls for assignments"}}
- "I usually wake up at 8 AM." -> {{"type": "fact", "category": "routine", "content": "Wakes up at 8 AM"}}
- "Please respond with shorter messages." -> {{"type": "preference", "category": "communication", "content": "Prefers concise, short responses"}}

If it is just a normal query, chat, or one-off task (e.g. "what is the weather", "remind me to pay bill", "yes", "okay"), return an empty list.

JSON Format:
{{
  "learnings": [
    {{
      "type": "preference|fact",
      "category": "string",
      "content": "string"
    }}
  ]
}}
"""
        try:
            response = await client.generate(prompt)
            result = parse_json_response(response)
            if result and isinstance(result, dict) and "learnings" in result:
                learnings = result["learnings"]
                if learnings:
                    logger.info(f"[{datetime.utcnow().isoformat()}] [LEARNING] Detected {len(learnings)} new learnings.")
                    async with AsyncSessionLocal() as db:
                        for l in learnings:
                            # Save to SQLite Memory table
                            await save_memories_from_extraction(
                                user_id=user_id,
                                memories=[{"content": l["content"], "type": l["type"]}],
                                db=db,
                                source="experience_loop"
                            )
                        await db.commit()
        except Exception as e:
            logger.warning(f"[{datetime.utcnow().isoformat()}] [LEARNING] Background processing failed: {e}")

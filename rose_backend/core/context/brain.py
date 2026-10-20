import json
from loguru import logger
from datetime import datetime
from core.llm.provider_router import HybridLLMClient
from core.utils.json_parser import parse_json_response

class ContextBrain:
    @staticmethod
    async def resolve_references(user_text: str, conversation_history: list) -> str:
        """
        Resolves pronouns ('it', 'that', 'tomorrow') based on recent conversation history.
        """
        if not user_text or len(user_text.strip()) < 3:
            return user_text
            
        client = HybridLLMClient(default_task="extraction")
        current_time = datetime.now().strftime("%A, %B %d, %Y %I:%M %p")
        
        # Format history
        history_str = ""
        for m in conversation_history[-6:]:  # Last 6 messages
            role = "ROSE" if m.role == "assistant" else "USER"
            history_str += f"{role}: {m.content}\n"
            
        if not history_str:
            return user_text # No context to resolve against
            
        prompt = f"""You are the Context Resolution layer for an AI assistant.
Your job is to resolve conversational pronouns and ambiguous references into explicit standalone sentences.

Current Date and Time: {current_time}

Recent Conversation:
{history_str}

User's Latest Message: "{user_text}"

CRITICAL RULES:
1. You MUST replace ambiguous pronouns ("it", "that", "he") and vague references ("the assignment", "the event") with the exact specific entity name from the history.
2. If the user says a short correction like "no, September" or "make it 10 AM", rewrite it as a full explicit instruction (e.g., "Change the DBMS assignment to September" or "Update the DBMS assignment time to 10 AM").
3. DO NOT change the intent of the message. If the user is asking a question, keep it a question.
4. DO NOT hallucinate or add extra facts, dates, times, or locations from the history into the user's message unless explicitly necessary to resolve a pronoun.
5. If the message is already clear and explicit, DO NOT modify it. Return it exactly as is.
6. Return ONLY a valid JSON object.

Examples:
- "it's due Friday" -> "The DBMS assignment is due Friday"
- "change it to next Monday" -> "Change the DBMS assignment to next Monday"
- "make it 10 AM" -> "Make the DBMS assignment at 10 AM"
- "when is my assignment?" -> "When is my DBMS assignment?"

JSON Format:
{{
  "resolved_text": "<The fully resolved, explicit standalone sentence>"
}}
"""
        try:
            response = await client.generate(prompt)
            result = parse_json_response(response)
            if result and isinstance(result, dict) and "resolved_text" in result:
                resolved = result["resolved_text"].strip()
                if resolved:
                    logger.info(f"[{datetime.utcnow().isoformat()}] [CONTEXT] Resolved '{user_text}' -> '{resolved}'")
                    return resolved
        except Exception as e:
            logger.warning(f"[{datetime.utcnow().isoformat()}] [CONTEXT] Failed to resolve context: {e}")
            
        return user_text

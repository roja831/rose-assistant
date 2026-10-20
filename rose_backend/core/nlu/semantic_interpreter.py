"""
Semantic Interpreter — uses Ollama to extract the true intent of the user's message.
Replaces keyword-based heuristics with context-aware LLM extraction.
"""
import json
from loguru import logger
from datetime import datetime
from core.llm.provider_router import HybridLLMClient
from core.utils.json_parser import parse_json_response

async def interpret_intent(text: str, context: dict | None = None) -> dict:
    """
    Given a user message and optional previous context, returns the semantic intent.
    Intents include: WEB_SEARCH, SHOPPING_SEARCH, IMAGE_SEARCH, CHAT, MODULE_ACTION.
    """
    client = HybridLLMClient(default_task="extraction")
    
    context_str = json.dumps(context) if context else "None"
    
    prompt = f"""You are the core NLU (Natural Language Understanding) engine for ROSE.
Your job is to determine the user's INTENT based on their message.

Previous context: {context_str}
Current message: "{text}"

Possible intents:
1. "SHOPPING_SEARCH": The user wants to buy something, look for product recommendations, or check prices (e.g., "I need a red dress under 3000", "Show me some phones").
2. "IMAGE_SEARCH": The user explicitly wants to see pictures/photos of something (e.g., "Show me pictures of cats").
3. "WEB_SEARCH": The user is asking a factual question that requires live web data, news, weather, or information outside of their personal modules (e.g., "Who is the CM of Kerala?", "What is the capital of France?").
4. "CHAT": General conversation, greetings, or questions that don't need a live search.
5. "MODULE_ACTION": The user wants to manipulate, store, OR READ their personal data (e.g., creating tasks, checking expenses, querying calendar events, asking about their schedule, or retrieving facts about themselves). This ALSO includes CONVERSATIONAL CORRECTIONS to a previous action (e.g., "no, September", "not October", "change it to tomorrow", "I meant 9:30"). If the user says "I have an assignment due", "I paid 500", "when is my assignment", "how much did I spend", or "remind me to...", it is a MODULE_ACTION. DO NOT use WEB_SEARCH for questions about the user's personal schedule, tasks, or corrections.

CRITICAL: Return ONLY a valid JSON object. No markdown formatting, no explanations.

JSON Format:
{{
  "intent": "<INTENT_NAME>",
  "parameters": {{
    "query": "<the optimized search query or subject>",
    "category": "<for shopping: clothing, electronics, etc. (optional)>",
    "color": "<(optional)>",
    "budget": "<(optional)>",
    "currency": "<(optional)>"
  }}
}}
"""
    try:
        response = await client.generate(prompt)
        result = parse_json_response(response)
        if result and isinstance(result, dict) and "intent" in result:
            logger.info(f"[{datetime.utcnow().isoformat()}] [NLU] Interpreted intent: {result.get('intent')} with params {result.get('parameters')}")
            return result
    except Exception as e:
        logger.warning(f"[{datetime.utcnow().isoformat()}] [NLU] Failed to interpret intent: {e}")
    
    # Fallback to chat
    return {"intent": "CHAT", "parameters": {}}

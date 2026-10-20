import asyncio
from core.context.brain import ContextBrain
from api.chat import Message
from models.database import Message as DBMessage

async def test_brain2():
    history = [
        DBMessage(id="1", role="user", content="I have a DBMS assignment"),
        DBMessage(id="2", role="assistant", content="Got it. I've noted that down.")
    ]
    resolved = await ContextBrain.resolve_references("it's due Friday", history)
    print(f"Original: it's due Friday")
    print(f"Resolved: {resolved}")
    
if __name__ == "__main__":
    asyncio.run(test_brain2())

import asyncio
from core.context.brain import ContextBrain
from api.chat import Message
from models.database import Message as DBMessage

async def test_brain():
    history = [
        DBMessage(id="1", role="user", content="I have a DBMS assignment"),
        DBMessage(id="2", role="assistant", content="Got it. I've noted that down."),
        DBMessage(id="3", role="user", content="it's due Friday"),
        DBMessage(id="4", role="assistant", content="Okay, the DBMS assignment is due on Friday."),
        DBMessage(id="5", role="user", content="actually change it to next Monday"),
        DBMessage(id="6", role="assistant", content="Updated the DBMS assignment to next Monday."),
        DBMessage(id="7", role="user", content="make it 10:00 a.m."),
        DBMessage(id="8", role="assistant", content="Updated to 10:00 AM next Monday."),
    ]
    
    resolved = await ContextBrain.resolve_references("when is my DBMS assignment", history)
    print(f"Original: when is my DBMS assignment")
    print(f"Resolved: {resolved}")
    
    resolved = await ContextBrain.resolve_references("it's", history)
    print(f"Original: it's")
    print(f"Resolved: {resolved}")
    
if __name__ == "__main__":
    asyncio.run(test_brain())

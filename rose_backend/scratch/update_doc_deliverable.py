import os
import sys
import json
import sqlite3
from dotenv import load_dotenv

load_dotenv('.env', override=True)
sys.path.insert(0, '.')

from api.modules.email_assistant import _generate_deliverable_pdf

documentary_title = "Proactive AI: The Mind Before the Command — Documentary Blueprint & Script"

full_script = """# PROACTIVE AI: THE MIND BEFORE THE COMMAND
## Complete Documentary Production Blueprint & Script

### LOGLINE
For seventy years, computers waited for human commands. Today, a new intelligence awakens: one that observes context, anticipates human intent, and acts before you ask.

---

### ACT I: THE REACTIVE TRAP (Duration: 12 Minutes)
**Setting:** A dimly lit server room transitioning into bustling city streets.
**Narration (Voiceover):**
"Since the dawn of computing, humanity has lived in a master-slave loop. The terminal cursor blinks—an eternal, lifeless interrogation: 'What do you want me to do?'
From punch cards to modern LLM chat boxes, the paradigm never changed. You prompt; it replies. You wait; it computes. But true human intelligence is not reactive. A great assistant doesn't wait for orders—they hand you the umbrella before the first raindrop falls."

**Visual & Sound Design:**
- Montages of users typing frantically, error dialogs, notification overload.
- Audio: Mechanical keyboard clicks transitioning into organic heartbeat frequencies.

---

### ACT II: THE ARCHITECTURE OF ANTICIPATION (Duration: 15 Minutes)
**Setting:** High-tech research lab with neural graph visualizations.
**Core Themes:**
1. Episodic vs. Semantic Memory in AI.
2. The Multimodal Sensor Fusion: Microphone, Camera, Location, Calendar, and Ambient Signals.
3. Real-Time Contextual Synthesis without latency penalties.

**Narration (Voiceover):**
"To anticipate someone's need, an AI cannot be a static text model. It must possess three pillars:
First, Persistent Memory—recalling not just facts, but relationships, habits, and preferences across weeks and months.
Second, Ambient Awareness—understanding time of day, location shifts, and emotional undertones.
Third, Autonomous Agency—the calculated courage to prepare actions, draft replies, and organize schedules before being nudged."

---

### ACT III: UNDER THE HOOD — NEURAL LOCAL EMBEDDINGS (Duration: 18 Minutes)
**Featuring:** Deep-dive walkthrough of on-device ML Kit OCR, local neural embeddings (Nomic/Gemma), and low-latency hybrid cloud failover.
**Key Sequence:**
- Showing an email arriving: "Project Submission Deadline Reminder".
- While the user is sleeping, the proactive assistant parses the email, identifies the deadline, cross-references calendar conflicts, reserves focus study time, and stages an approved draft.
- The morning brief: "You have a deadline at 5 PM. I have blocked 2 hours at 1 PM and drafted your submission email."

---

### ACT IV: THE ETHICAL FRONTIERS & USER SOVEREIGNTY (Duration: 12 Minutes)
**Core Conflict:** Where does helpfulness end and surveillance begin?
**The Solution: The "Human-in-the-Loop" Guardrail:**
- Proactive suggestions require explicit 1-tap confirmation ("Approve & Execute").
- Private data never leaves the device without user consent.
- Zero black-box surprises.

---

### ACT V: TOMORROW'S COEXISTENCE (Duration: 10 Minutes)
**Climax:** A vision of a world where technology works silently in the background, liberating human focus for creative and emotional endeavors.
**Narration (Final Lines):**
"The future of artificial intelligence is not about bigger chatbots. It is about quieter companions. Systems that understand context, respect boundaries, and empower human lives before a single word is uttered."

---

### PRODUCTION GUIDELINES & SPECIFICATIONS
- **Visual Palette:** Deep midnight navy (#0B0C10), bioluminescent cyan accents (#00CEC9), warm amber highlights.
- **Aspect Ratio:** 2.39:1 Anamorphic Widescreen.
- **Soundtrack:** Neo-classical ambient synthesis (analog Moog synthesizers combined with live string quartets).
- **Target Audience:** Technologists, AI researchers, creative storytellers, and general audiences fascinated by the next computing revolution.
"""

# Generate PDF
pdf_url = _generate_deliverable_pdf(
    documentary_title,
    full_script,
    sender="Roja Sebastian <roja.seb.2004@gmail.com>"
)
print("Generated PDF:", pdf_url)

conn = sqlite3.connect('rose.db')
cursor = conn.cursor()

extracted = {
    "category": "Action Item",
    "action_summary": "Created a complete 5-act documentary production blueprint, narration script, and production guidelines for Proactive AI.",
    "is_action_required": True,
    "is_work_deliverable": True,
    "deliverable_title": documentary_title,
    "task_title": "Documentary: Proactive AI - Full Blueprint & Script",
    "priority": "high",
    "pdf_url": pdf_url,
    "due_date": "2026-10-25"
}

cursor.execute("""
    UPDATE email_action_logs
    SET action_summary = ?,
        draft_reply = ?,
        extracted_data = ?
    WHERE id = 'bec37bc6-9186-4590-bdc7-2e330aec4913'
""", (
    "Created a complete 5-act documentary production blueprint, narration script, and production guidelines for Proactive AI.",
    f"Hi Roja,\n\nI have created and completed the full production blueprint and script for the documentary on Proactive AI.\n\n{full_script}\n\nBest regards,\nROSE AI Assistant",
    json.dumps(extracted)
))

conn.commit()
print("Updated log row count:", cursor.rowcount)
conn.close()

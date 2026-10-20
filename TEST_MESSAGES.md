# ROSE — Test Message Catalog

Copy/paste these into the chat to exercise every implemented feature.
Send them **one at a time** and watch the backend log (`[CHAT]`, `[EXTRACT]`,
`[PROACTIVE]`) plus the in-app result.

> Tip: "arya" is the test user. Replace contact names with real saved contacts,
> and grant the permissions ROSE asks for (first time only).

---

## 0. Quick smoke test (5 minutes)

If you only run five messages, run these — they cover the highest-risk paths:

| Message | Expected |
|---|---|
| `I need to submit my DBMS assignment by Friday` | Task named **"DBMS assignment"** (never "Friday") with a Friday deadline. |
| `I have so many tasks to do today` | **Lists** tasks. Must not create "Tasks for Today". |
| `add paracetamol 500mg twice a day` | **Two** medication rows: 08:00 and 20:00. |
| `remind me to call Arya at 6pm` | Reminder on the Reminders page at 6:00 PM. |
| `I am going out by 5 o'clock` | Brief: tasks due before 5, the evening dose, your stored habit; offers to postpone. |

Then check the **Timeline** for today: everything above should be in time order.

---

## 1. Chat & General Q&A (no side effects)

| Message | What to verify |
|---|---|
| `hi` | Normal streamed reply. Must **NOT** create an extraction. |
| `who are you` | Plain conversational reply, no `[EXTRACT] Entities` line. |
| `what is the capital of Japan` | General knowledge answer. |
| `tell me a joke` | Chat-only response. |

**Expected:** `[CHAT] Skipped background extraction (chit-chat, no data)`.

---

## 2. Tasks

| Message | What to verify |
|---|---|
| `add task submit report by tomorrow 5pm` | Task created + T-24h/T-1h/T-5m reminders. |
| `remind me to call the dentist on Monday at 10am` | Task + reminder at the right time. |
| `my tasks` | Lists saved tasks. |
| `mark the report task as done` | Task completed. |

---

## 3. Memory

| Message | What to verify |
|---|---|
| `remember my wifi password is hunter2` | Memory item saved. |
| `remember that amma's birthday is June 12` | Saved as a dated fact. |
| `what is my wifi password` | Recalls it. |
| `forget my wifi password` | Deletes it. |

---

## 4. Expenses

| Message | What to verify |
|---|---|
| `I spent 450 on groceries` | Expense 450 logged, category Groceries. |
| `paid 120 for petrol today` | Expense + category Fuel. |
| `show my expenses this month` | Summary list. |
| `how much did I spend on food` | Category total. |

---

## 5. Bank SMS Auto-Capture (Notification Listener)

Enable **Notification access** for ROSE first, then send a real bank SMS.

| Trigger | What to verify |
|---|---|
| SMS from `HDFCBK`/`SBI`/`ICICI` with `debited`/`credited` | Auto-parsed, expense saved (`source: bank_sms`). |
| `show my last bank transaction` | Shows the parsed transaction. |
| `what's my balance` | Balance from the SMS body (if present). |

**Patterns supported:** HDFC, SBI, ICICI, Axis, Kotak, YES, PNB, BOI, Canara, IndusInd.
**Expected log:** `[EXTRACT] ... source=bank_sms` + `extraction_complete` WS event.

---

## 6. Medications

| Message | What to verify |
|---|---|
| `I take Metformin 500mg every day at 9am` | Med saved + T-30m/T-5m reminders. |
| `remind me to take my BP tablet at 8pm` | Scheduled reminders created. |
| `my medications` | Lists meds. |
| `I took my tablet` | Marks dose taken. |

---

## 7. Calendar & Timeline

| Message | What to verify |
|---|---|
| `add a meeting with Ravi tomorrow at 3pm` | Calendar event created. |
| `schedule a doctor appointment on Friday 11am` | Event + reminder. |
| `what's on my calendar today` | Day agenda. |
| `add to my timeline: started new job today` | Timeline entry. |
| `show my timeline` | Chronological list. |

---

## 8. Inventory

| Message | What to verify |
|---|---|
| `I have 5kg rice at home` | Inventory item tracked. |
| `used 2kg rice today` | Stock reduced. |
| `show my inventory` | Current stock list. |
| `what's running low` | Low-stock items. |

---

## 9. Bills

| Message | What to verify |
|---|---|
| `my electricity bill is 1450 due on the 20th` | Bill saved + reminder. |
| `add water bill 300 due next Monday` | Bill + reminder. |
| `what bills are due this week` | Upcoming dues. |
| `I paid the electricity bill` | Marked paid. |

---

## 10. Shopping

| Message | What to verify |
|---|---|
| `add milk and eggs to my shopping list` | Items added. |
| `what should I buy for dinner` | Recommends items. |
| `show my shopping list` | Current list. |
| `bought milk, remove it` | Item removed. |

---

## 11. News & Briefings

| Message | What to verify |
|---|---|
| `what's the news` | Daily headlines. |
| `give me the sports news` | Category news. |
| `tech news today` | Category news. |
| `morning briefing` | Consolidated brief (news + tasks + expenses). |

---

## 12. Location

| Message | What to verify |
|---|---|
| `where am I` | Reverse-geocoded current location. |
| `share my location with amma on WhatsApp` | Location sent (needs perms). |
| `send my live location to my brother on WhatsApp` | Parsed as `send_whatsapp`, contact `my brother`. |
| `what is the weather in Pala` | Location-aware answer. |

---

## 13. Proactive Monitoring (core agent feature)

| Message | What to verify |
|---|---|
| `watch my emails and call me when NBTL email arrives` | Rule `monitor_notification`, action `call`. |
| `monitor WhatsApp and alert me when amma messages me` | Rule created, alert on match. |
| `tell me when I get a message from Ravi` | Same rule path. |
| `notify me if I get any bank SMS` | Bank-SMS trigger rule. |

**Expected:** `proactive_action` WS event, permission flow, rule persisted.

---

## 14. Proactive Call ("call me")

| Message | What to verify |
|---|---|
| `call me in 2 minutes` | APScheduler job, CallKit ring + `auto_open_voice`. |
| `call me now` | Rings within ~2s and opens the voice screen. |

**Expected log:** `[PROACTIVE] Scheduled auto voice-call in 2s`.

---

## 15. Send Messages (WhatsApp / SMS / Email / Voice Note)

| Message | What to verify |
|---|---|
| `send hai to dona on WhatsApp` | Text `hai` to dona. **No location attached.** |
| `send a message to amma saying I'll be late` | Message extracted after `saying`. |
| `send an SMS to Ravi: reached home` | Channel must be **SMS**, not WhatsApp. |
| `send my live location to bro on WhatsApp` | Location share (opt-in flag set). |
| `email the report to ravi@example.com` | Opens mailto: draft with subject/body. |
| `send a voice note to amma saying good night` | TTS to WhatsApp voice note. |
| `send a voice message to Arya in WhatsApp` | Voice-note intent + contact `arya`; ROSE asks **what it should say** (never sends "in whatsapp"). |
| `voice message Arya in WhatsApp about calling her in 10 minutes` | Spoken text = "calling her in 10 minutes". |

**Voice note flow:** the app synthesises the words to a `.wav`, shares it to that
WhatsApp chat, ROSE's accessibility service answers WhatsApp's **"Share with
Arya?" → OK** dialog and then taps the chat's Send button (the service only ever
taps a real OK/Send node — it never blind-taps while a dialog is open). If the
contact has no saved number, ROSE asks for it once ("what is Arya's number?"),
remembers it forever, then asks what the note should say before sending.

**Regression checks (must pass):**
- `send hi to dona on whatsapp` gives contact `dona` (NOT `dona on`)
- `call mom on video call` gives contact `mom` (NOT `mom on`)
- `send sms to amma now` gives contact `amma` (NOT `amma now`)

---

## 16. Calls (Phone / WhatsApp)

| Message | What to verify |
|---|---|
| `call amma` | Dials the saved contact's real number. |
| `call 9876543210` | Dials the number directly. |
| `whatsapp call amma` | WhatsApp voice call. |
| `video call mom` | WhatsApp video call. |
| `call dona on whatsapp` | WhatsApp call, contact `dona`. |

**Safety check:** if the contact has no saved number, ROSE must **ask** for it
rather than dialing a name. Then reply with the number — it is remembered
("ask once, remember forever").

---

## 17. Emergency Alert

| Message | What to verify |
|---|---|
| `emergency! send my location to mom` | Emergency path + location to mom. |
| `help me, alert amma` | Alert dispatched. |
| `send emergency msg to mom` | Message `emergency msg` extracted. |

---

## 18. Driving Mode

| Message | What to verify |
|---|---|
| `activate driving mode` | Call-intercept service on. |
| `I'm driving, auto reply that I'll call back` | Custom auto-reply saved. |
| `stop driving mode` | Intercept off. |
| Then call the phone from another number | AI auto-replies. |

---

## 19. Scheduled / Delayed Actions

| Message | What to verify |
|---|---|
| `send hai to dona on whatsapp after 3 minutes` | Confirm now, **send later**. |
| `send amma a message at 7pm that I'm coming` | Fires at 19:00. |
| `whatsapp call amma in 1 hour` | Call scheduled. |
| `send the report to ravi@example.com at 9am on monday` | Scheduled email. |

**Expected:** the app must NOT open WhatsApp/SMS at confirm-time
(`[Proactive] ... was scheduled — will fire via proactive_scheduled_action.`),
and at the target time the `proactive_scheduled_action` event fires the action.

---

## 20. Reminder Calls (AI Relay)

| Message | What to verify |
|---|---|
| `call amma and tell her I'll be late` | AI relay call placed to amma. |
| `remind me to wish dad at 6pm` | Reminder call scheduled. |
| `cancel my reminder calls` | Cancelled. |
| After the relay call ends | `ai_call_summary` WS event, chat refreshes. |

---

## 21. Contacts

| Message | What to verify |
|---|---|
| `save amma's number as 9876543210` | Contact saved + alias remembered. |
| `amrutha's number is 9447001122` | Saved. |
| `what's amma's number` | Recalls it. |
| `who is dona` | Contact lookup. |

---

## 22. Hurry Mode

| Message / Action | What to verify |
|---|---|
| Open the Hurry screen | Emergency checklist loads (`GET /api/modules/hurry`). |
| Toggle each checklist item | State persists. |

---

## 23. Extractions Review

| Message / Action | What to verify |
|---|---|
| `I spent 300 on dinner` | Banner appears on the Expenses screen. |
| Tap **Confirm** | Expense committed. |
| Tap **Dismiss** | Item removed. |

**Route check:** `GET /api/modules/extractions?status=pending` must return **200**
(was a 404 before the trailing-slash fix).

---

## 24. Voice Input / Read-Aloud

| Action | What to verify |
|---|---|
| Hold mic, speak `add task buy milk` | Transcribed + task created. |
| Enable *Read aloud reply* in Settings | ROSE speaks its reply (only when actively replying). |
| Say `stop` while speaking | TTS stops. |

---

## 25. File / Image Upload

| Action | What to verify |
|---|---|
| Attach a **PDF** via the attachment button | Uploaded + summarized. |
| Attach a **photo** of a receipt | Uploaded + expense extraction offered. |

---

## 26. Extraction Correctness — the bugs that were fixed

These are the highest-value tests: each one reproduced a real bug. Run them in
order and watch the backend log for `[SEMANTIC]`, `[PLANNER]` and
`ROSE (module action)`.

| Message | What to verify |
|---|---|
| `I need to submit my DBMS assignment by Friday` | Task titled **"DBMS assignment"** — **NEVER "Friday"**. Deadline resolved to the real next Friday. Log: `intent=CREATE_DEADLINE domain=DUE_DATE`, then `Created task '…'` with the assignment name. |
| `I have finished the DBMS assignment` | That task is marked complete. Open the **Timeline** for today → it appears as a **done** entry (struck-through / ticked). |
| `I have so many tasks to do today` | **Lists** your real open tasks. Must **NOT** create a task called "Tasks for Today" (that was a phantom-task bug). |
| `my assignments` | Same: a *query*, never a creation. |
| `what are my task to do` | **Instant** (no LLM wait) and it names the task: *"You have 1 pending task(s): • DBMS assignment — Fri 25 Sep, 6:00 AM"*. |
| then `which` | ROSE **answers from that list** (the real rows are in the chat history). It must not say "could you clarify". |
| `my medications` | Instantly lists meds with times: *Paracetamol — 08:00 · twice a day*. |
| `my bills` / `my reminders` / `my inventory` / `my shopping list` | Same instant, content-carrying reply. |
| `what do you remember about me` | Lists the stored facts. |
| `add milk to my shopping list` | Goes through the normal pipeline and **creates** it (the read fast-path must never swallow a command). |

**Rule being tested:** a query answers from the database instantly with real rows;
a command is never mistaken for a query.
| `I finished it` (with 2+ open tasks) | ROSE **asks which one** instead of guessing. |
| `delete all my tasks` | Deletes **only tasks**. Medications, bills, expenses and memories must be untouched. |
| `change the DBMS assignment to Monday` | Edits the **existing** task's date (log: `Updated task '…'`). Must not create a second task. |
| `delete the DBMS assignment` | Removes just that one task. |
| `what bills are due` | Lists pending bills. |
| `what do you remember about me` | Lists your stored memories. |
| `show my reminders` | Lists upcoming reminders. |

**Rule being tested:** a bare date/time can never become a record's name, and a
"…_LIST" request can never create a row.

---

## 27. Medication — dose schedules & reminders

| Message | What to verify |
|---|---|
| `add paracetamol 500mg twice a day` | **TWO** rows on the Medications page: `Paracetamol` (08:00) and `Paracetamol (evening)` (20:00). Each gets its own T-30m/T-5m reminder call. |
| `I take Metformin 500mg every day at 9am` | One row at 09:00 with a 9 AM reminder. |
| `amoxicillin 3 times a day` | Three rows: 08:00, 14:00, 20:00. |
| `tablet at 9am` | One row at 09:00 (an explicit time wins). |
| `medicine at night` | One row at 21:00. |
| `every 6 hours` | Four evenly spaced doses. |
| `my medications` | Lists meds with their times. |
| `change the paracetamol to 10am` | Updates the time and reschedules the reminder. |
| Ignore a reminder call | It is **snoozed 5 minutes** and called again. |
| `delete the paracetamol` | Removes that medication only. |

**Why it matters:** before the fix, "twice a day" was discarded — one row at the
08:00 default, so the second dose was **never** reminded.


---

## 28. Reminders (manual → Reminder page)

| Message | What to verify |
|---|---|
| `remind me to call Arya at 6pm` | Appears on the **Reminders** page at 6:00 PM with the title "call Arya". Log: `module='reminder' action='create'`. |
| `remind me to take my medicine at 9pm` | Reminder row + a call at 9 PM. |
| `remind me at 7am tomorrow` | Reminder for tomorrow 07:00. |
| `call me in 10 minutes about the meeting` | In-app call rings **your** phone after 10 minutes. |
| `call me now` | Immediate in-app call. |
| `show my reminders` | Lists them. |
| `delete that reminder` | Removes it. |

**Why it matters:** a reminder intent arrives with **no domain span**, and it used
to be swallowed as plain chat — the reminder was never created at all.

---

## 29. Situational Awareness (the new engine)

Say the phrase, then read ROSE's reply: it should volunteer the *relevant* thing
in one or two lines, and offer to postpone where that makes sense.

Preparation: have one open task due today, one medication dose later today, and
one habit stored.

| Message | What to verify |
|---|---|
| `I am going out by 5 o'clock` | Names tasks due before 5 PM and offers *"want me to move it to tomorrow?"*. Names any dose falling while you're out (e.g. "Paracetamol (evening) at 8:00 PM"). |
| `I am going outside` | If a habit is stored, reminds you of it — *"you usually forget your wallet — take it"*. |
| `I am going out in 30 minutes` | Same, using the 30-minute departure. |
| `good night` | Bedtime brief: doses due before bed, tomorrow's first commitment. |
| `good morning` | Waking brief: today's agenda and the first task. |
| `I'm in a meeting` | Busy brief — only genuinely urgent things. |
| `I'm back home` | Returning brief. |

### Storing the habit it should recall

| Message | What to verify |
|---|---|
| `I have a habit of forgetting my wallet when I go outside` | Saved as a habit/pattern (Habits or Memory page). |
| Then say `I am going outside` | ROSE reminds you about the wallet **in your own words**. |

### Quietness (must NOT be annoying)

| Message | What to verify |
|---|---|
| `what is the CM of Kerala` | Pure web answer. **No** "you are in Pala / Choondacherry…" preamble. |
| `hi` | Short greeting. Does not recite your city, weather or profile. |
| `tell me a joke` | Chat only. No task/med list dumped. |
| `I am going outside` (nothing relevant stored) | A normal short reply — no invented reminders. |

**Rule being tested:** awareness ≠ announcing. ROSE may *use* your city, weather
and stored data, but must never narrate them back unprompted.



---

## 30. Context Awareness (time / weather / location)

| Message | What to verify |
|---|---|
| `what is the date today` | Answered from the **real clock** (correct year — 2026). |
| `what time is it` | Real local time with the correct UTC offset. |
| `what day is it` | Correct weekday. |
| `what's the weather` | Live temperature for **your** location (wttr.in). |
| `will it rain today` | Live forecast, not a guess. |
| `what's the temperature in Kochi` | Weather for the named city. |
| `what year is it` | **2026** — the model's training data must not override this. |
| `what is happening in the news` | Current news (News module / web). |

**Expected:** never "I don't know the date", never a stale year, and never the
words "search results" or "live data".

---

## 31. Web Search & Current (2026) Facts

| Message | What to verify |
|---|---|
| `who is the CM of Kerala` | A single direct answer naming the current Chief Minister. No Wikipedia brackets, no "search results" phrasing. |
| `which country is hosting the BRICS summit 2026` | States the current host (or says it couldn't verify). Must not present 2023/2025 as current. |
| `who won the last IPL` | Current winner, correct year. |
| `what is the price of gold today` | Live figure. |
| `latest news about ISRO` | Fresh headlines. |
| `what is the capital of Japan` | General knowledge — answered **without** a web search. |

**Tense rule:** an old snippet saying an event "will take place" must be
rephrased as past tense ("took place") for years before 2026.

---

## 32. Corrections, References & Multi-Action

| Message | What to verify |
|---|---|
| `add a meeting with Ravi tomorrow at 3pm` then `No, make it September 25` | The **same** event is corrected (no duplicate). Log: `[PLANNER]` with a resolved target. |
| `remind me to take it at 10 AM` (after a medicine message) | "it" resolves to the previous medicine via the active-entity context. |
| `delete that` | Asks or resolves to the immediately previous item — never a random row. |
| `add milk to my shopping list and remind me to buy it at 6pm` | **Two** actions from one message: shopping item + reminder. |
| `I spent 500 on groceries and my electricity bill is due on the 20th` | Two actions: expense + bill. |
| `change that to Friday` | Update path, not a new record. |

---

## 33. Cross-Module Safety & Full System Run

| Message | What to verify |
|---|---|
| `delete all my tasks` | Only `tasks` shrinks. Check Medications / Expenses / Bills / Inventory pages are intact. |
| `delete all my medications` | Only medications. Tasks untouched. |
| `delete all my memories` | Only memories. |
| `delete everything` | ROSE asks for clarification — it must not wipe every table at once. |

### Suggested full run order (end-to-end)

| # | Message | Expected |
|---|---|---|
| 1 | `hi` | Normal reply, no extraction. |
| 2 | `I need to submit my DBMS assignment by Friday` | Tasks page shows **"DBMS assignment"** with the Friday deadline. |
| 3 | `I have so many tasks to do today` | Lists it. No phantom "Tasks for Today". |
| 4 | `add paracetamol 500mg twice a day` | Medications shows **2** doses (08:00 + 20:00). |
| 5 | `spent 450 on groceries` | Expenses row. |
| 6 | `my electricity bill is 1450 due on the 20th` | Bills row + reminder. |
| 7 | `Ravi's birthday is June 12` | Calendar (repeats yearly). |
| 8 | `I have 5kg rice at home` | Inventory. |
| 9 | `add milk and eggs to my shopping list` | Shopping list. |
| 10 | `I have a habit of forgetting my wallet when I go outside` | Memory/Habit stored. |
| 11 | `remind me to call Arya at 6pm` | Reminders page, 6:00 PM. |
| 12 | `I am going out by 5 o'clock` | **Awareness brief**: tasks before 5, the 8 PM dose, the wallet habit, offer to postpone. |
| 13 | `what is the date today` | Real date (2026). |
| 14 | `what's the weather` | Live weather. |
| 15 | `who is the CM of Kerala` | Current answer — and **no** recital of your city. |
| 16 | `I have finished the DBMS assignment` | Timeline shows it **done**. |
| 17 | `change the electricity bill to the 25th` | Bill updated in place. |
| 18 | `delete the milk from my shopping list` | That item removed. |

**Pass criteria:** each module page reflects its own step, the Timeline shows
today's items in time order with finished ones ticked, and ROSE never invents a
row it was not told about.


---

## 34. Long-Term Memory (facts that persist and update)

ROSE learns these in the **background** — the reply is never delayed. Watch the
backend log for `[MEMORY_PIPE] fact created/updated` and `[TASKS]`.

| # | Message | Expected |
|---|---|---|
| 1 | `I work in Infopark Kakkanad.` | `user_facts` gains `office_location = Infopark Kakkanad` (log: `[FACTS] created`). |
| 2 | `Where is my office?` | Instant answer from memory: *"Your office is Infopark Kakkanad."* — no model latency, no invention. |
| 3 | `I moved my office to Cyberpark Kozhikode.` | **UPDATED**, not duplicated: `office_location` still has exactly **one** row, now `Cyberpark Kozhikode`. Log: `[FACTS] UPDATED`. |
| 3b | `Where is my office?` again | Answers with **Cyberpark Kozhikode**. |
| 4 | `I have an assignment due Friday.` | One task created with the Friday date. |
| 5 | `It is not Friday, it is next Monday.` | The **same** task is updated to next Monday. **No duplicate** — the Tasks page must still show one row (the corrected date wins; the negated "Friday" is ignored). |
| 5b | `What are my upcoming tasks?` | Lists only active tasks, with real titles and dates. |
| 6 | `My office is Infopark Kakkanad.` (same value again) | Reinforced, **not** duplicated. |
| 7 | `Hello Rose.` | Nothing stored: no fact, no task, and **no model call at all**. |
| 8 | After all of the above | Tasks / Medicine / Expenses / Shopping / Bills / Busy mode / Chat / Voice / TTS / Video call all still work exactly as before. |

### Indirect references ROSE now resolves

| Message | Resolves through |
|---|---|
| `Where is my office?` / `What's the weather at my office?` | `office_location` → then the weather service gets that place |
| `How do I go to my office?` | `office_location` → navigation |
| `What is my home address?` | `home_location` |
| `Which college do I study at?` | `college_location` |

The user never has to repeat a location ROSE already knows.

### What must NOT become a permanent fact

| Message | Expected |
|---|---|
| `I have an assignment due Friday.` | A **task**, never a `user_facts` row (tasks/appointments are not facts). |
| `remind me to pay the bill at 6pm` | A reminder — no fact. |
| `what's the weather` | No fact. |
| `thanks!` / `ok` / `good night` | Nothing at all. |

**Architecture reminder:** reply first, remember in parallel. The short-term
`conversation_cache` expires; only `user_facts` is permanent, and actionable
items live in the existing task system (no second task table).


---

## 35. Response Speed & the log-derived fixes

Measured from a real session: a reply took **~21 s** (≈10 s LangExtract + ≈11 s
generation). These checks lock in the fixes.

| Message | Expected |
|---|---|
| `i have spend 250 on groceries` | **Instant** expense saved (log: `FAST-PATH write → module=expense`), reply *"Recorded expense of 250.0 for groceries"*. Previously it waited ~10 s for LangExtract. |
| `remind me to call arya at 6pm Tommorow` | Reminder created **at 18:00 tomorrow** — the time must NOT collapse to `12:00 AM`. Log: `FAST-PATH write → module=reminder entities={'name': 'call arya', 'time': '18:00', 'date': '…'}`. |
| `remind me to take my medicine at 9pm` | Reminder at `21:00`. |
| `i have so many tasks to do` | **Instant** task list (log: `FAST-PATH read query → module=task`). Must not be a generic "I understand you have tasks" reply. |
| `i am going out at 8.45am Tommorow` | Log must read `[AWARENESS] situation=leaving_out departure=<tomorrow> 08:45:00` — **not** today's current time. |
| `i paid the electricity bill` | Goes to **Bills**, not Expenses. |
| Any slow message | Log shows `[SEMANTIC] extraction slower than 2.5s — replying now, finishing in background`, the reply arrives immediately, and the module page still updates via `extraction_complete`. |

### Regression: the crash

| Step | Expected |
|---|---|
| `i need to submit my dbms assignment by Friday` → ROSE asks *"I already have a task similar…"* → reply `no` | Normal reply. Must **not** log `_prepare_message_reply failed: local variable 'intent_type' referenced before assignment` (this 500'd the whole turn). |

### Speed expectations

| | Before | Target |
|---|---|---|
| Instant paths (expense / reminder / lists / facts / clock / weather) | 10–13 s | **< 1 s** |
| Normal chat | ~11 s generation | unchanged (~11 s, that is the local model) |
| Message needing LangExtract | ~21 s | reply in ~2.5 s, extraction finishes in the background |

> If you want normal chat to be faster too, the win is in the model/prompt, not
> the pipeline: `OLLAMA_MODEL` is `qwen2.5:3b` today (see `.env`).


---

## 36. Clothing Size by Chat + Settings/Onboarding cleanup

### The size is now told to ROSE, not picked from a list

The **Clothing Size** picker (XS/S/M/L/XL/XXL) was removed from Settings **and**
from onboarding. Instead, say it once and ROSE remembers it for every later
recommendation.

| Message | Expected |
|---|---|
| `My t-shirt size is M.` | Log: `[FACTS] created shirt_size = 'M'`. Nothing to tap anywhere. |
| `my shoe size is 9` | `shoe_size = '9'`. |
| `my jeans size is 32` | `pant_size = '32'`. |
| `recommend a t-shirt for me` | The reply uses **size M/L from memory** (log: `[QUICK_CTX] 1 fact(s)`), and ROSE does **not** ask for the size again. |
| `My shirt size is L now.` | **UPDATED in place** — `shirt_size` still has exactly one row, now `L`. It must **not** be filed as `office_location` (phi3 really did this once; a deterministic guard now prevents it). |
| `where is my office?` (after a size change) | Still answers with the real office — a size can never overwrite a location. |
| `I work at Infopark Kakkanad.` | Still stored normally (the size guard must not block real facts). |

### Settings — what is gone

Open **Settings** and confirm:

| Removed | Was |
|---|---|
| Clothing Size (XS…XXL chips) | in **Profile** |
| AI Personality section | **AI Name** field, **Wake Word** field, **Enable Wake Word** switch |

Still present and working: nickname, gender, appearance, **Voice Settings**
(voice + speed + read-aloud), reminders, chat preferences, daily check-in,
proactive permissions, account.

### Onboarding — what is gone

Walk through onboarding as a **new account**:

| Removed | Was |
|---|---|
| Clothing Size (XS…XXL chips) | step 3 "Shopping & Daily Check-in" |
| AI name | was sent silently on finish; no longer collected or sent |

Still asked: **what ROSE calls you** (step 1), **voice** (step 2), **gender +
daily check-in** (step 3), **permissions** (step 4).

### Wake word is off

| Check | Expected |
|---|---|
| Open the app, say "hey Rose" / "rose" | **Nothing happens** — the microphone is not held open. Log (Flutter): `Wake word disabled, not starting`. |
| Complete onboarding on a fresh account | The saved value is `wake_word_enabled = false`; the mic never opens. |
| Settings | Has **no** wake-word control at all. |

Everything else (the in-app mic button in chat, voice calls, TTS) is unchanged.


---

## §37 · Hurry Mode is now data-driven, and Busy Mode speaks your words

### Why this changed

Two reported problems:

1. You told ROSE *"I always forget to take my wallet when I go outside"*, and
   Hurry Mode never showed it. The old endpoint asked the LLM to invent a
   checklist from only 3 context items (urgent tasks, **all** medications,
   overdue bills) and fell back to filler like *"Drive safe!"* — so a stated
   habit had no way to appear.
2. In Busy Mode the call was auto-answered but **the caller heard nothing**.
   The speech was played on the media audio path, so the in-call echo canceller
   suppressed it. Also the card said "Driving Mode" and no Dart code ever called
   the busy-mode native method.

### Hurry Mode — what changes for you

The list is now built **only from your own rows**: tasks due today/overdue, the
next dose(s) of the day, **your stated habits**, today's events, bills due
today/tomorrow, shopping items, what has run out at home, and leaving-the-house
essentials. It is instant (nothing is generated).

First, store the habit:

| Say this | Then |
|---|---|
| `I have a habit of forgetting my wallet when I go outside` | Habit saved |
| *(open Hurry Mode)* | The line **"I forget my wallet when going outside"** appears |

| Check | Expected |
|---|---|
| A task due today exists | `Submit DBMS assignment — due 11:00 PM` in the list |
| A dose at 20:00, now is 18:00 | `Take Paracetamol (evening) (8:00 PM)` |
| Bill due tomorrow | `Pay Electricity ₹1450` |
| Rice is `out_of_stock` | `Rice is finished at home` |
| Milk on the shopping list | `Buy Milk` |
| A birthday/meeting today | `Team standup at 10:00 AM` |
| **Nothing at all pending** | `Nothing pending right now — you're all caught up!` (never an error or a generic filler) |
| A habit with no going-out/sleep context (e.g. *guitar practice*) | **Not** shown |

Every line is also spoken aloud when you open the screen (unchanged behaviour),
and **Read Again** replays it.

### Busy Mode — the caller now hears a real message

| Check | Expected |
|---|---|
| Open **Hurry Mode** | The card says **Busy Mode** (no longer "Driving Mode") with a **What should I tell callers?** text field |
| Type `I am in a meeting, I will call back after 6`, tap 💾 | Snackbar `Call message saved`; it survives an app restart |
| Toggle **Busy Mode** on | ROSE asks for phone permission once, then says *"Busy mode on…"* |
| Call your phone from another number | The call is auto-answered on speakerphone and **the caller hears your message**, then the call ends |
| After the call | A summary appears in chat (caller number + the words used) |
| Toggle off | `Busy mode off.` |

Voice/chat control — say it in the app instead of typing:

| Say | Effect |
|---|---|
| `I'm in a meeting` | Busy Mode armed; default message mentions *meeting* + *call back* |
| `I am in a meeting, tell them I will call back after 6` | Armed, and the caller hears **"I will call back after 6"** |
| `I'm in a class, tell them I'll message later` | Armed, activity = `class` |
| `busy mode on` / `I'm busy for 2 hours` | Armed (duration parsed) |
| `busy mode off` / `I'm free` / `meeting over` | Disarmed |

Diagnostics on the phone:

```
adb logcat -s RoseCallReceiver      # auto-answer path
```
| Log line | Means |
|---|---|
| `Audio prepared: MODE_IN_COMMUNICATION, speaker ON, volumes maxed` | uplink routing applied |
| `TTS routed to USAGE_VOICE_COMMUNICATION` | speech is on the call path (the key fix) |
| `Call not connected yet - retry N` | waited for the call to actually connect |
| `Speaking reply to caller: …` | the caller can hear it |
| `Reply finished - ending call` | clean hang-up |
| `TTS init failed` | Android has no speech engine installed |

### Validation

| Suite | Result |
|---|---|
| Backend | **395 passed** (+22 in `tests/test_hurry_and_busy_mode.py`) |
| Kotlin | `gradlew :app:compileDebugKotlin` → **exit 0** |
| Flutter | `flutter analyze` → **0 errors** (7 pre-existing info lints in `timeline_screen.dart`) |

**Rebuild + reinstall the app** — the call-audio fix is native, so a hot reload
cannot apply it. Keep **Settings → Accessibility → "ROSE Auto-Send"** enabled
for the message-sending flows.

**Honest limitation:** Android has no public API to inject audio into a cellular
uplink, so this uses the standard speakerphone + voice-call-stream routing. If
your ROM's echo canceller still suppresses it, the logcat lines above will show
exactly which step succeeded, and the message can be delivered as an SMS
fallback instead.


# ROSE - MCA Project Review Report
## Reactive Omniscient Smart Experience

---

## 1. PROJECT INTRODUCTION

### Recommended Project Title
**ROSE - Reactive Omniscient Smart Experience: An AI-Powered Personal Assistant with Voice Interaction Capabilities**

### Short Title
**ROSE - AI Personal Assistant**

### One-Line Description
A proactive AI personal assistant that combines voice interaction, natural language understanding, memory management, and intelligent automation to help users manage tasks, expenses, health, and daily activities through conversational interfaces.

---

## 2. EXISTING SYSTEM

### Current User Behavior (Without ROSE)
1. **Task Management:** Users manually create/track tasks using separate apps (Todoist, Google Tasks, Notion)
2. **Expense Tracking:** Manual entry into apps like Walnut, Expense Manager, or spreadsheets
3. **Medication Reminders:** Separate pill-reminder apps or manual tracking
4. **Information Retrieval:** Separate apps for web search, news, weather, location queries
5. **Voice Assistants:** Single-purpose assistants (Siri, Google Assistant) lacking deep personalization and memory
6. **Personal Memory:** No centralized system to remember user preferences, patterns, forgetfulness
7. **Scheduling:** Separate calendar apps with manual event entry
8. **Bill Payments:** Manual tracking without automated reminders

### Existing Technologies/Systems
- **Generic Voice Assistants:** Siri, Google Assistant, Alexa - lack persistent memory and personalization
- **Task Apps:** Todoist, Microsoft To-Do, Any.do - no AI integration
- **Expense Trackers:** Walnut, Money Manager - require manual data entry
- **Medical Reminders:** Medscape, Pill Reminder - standalone, not integrated
- **Note-Taking:** Notion, Obsidian - knowledge management without AI orchestration

### Existing Workflow
User → Multiple Apps → Manual Entry → Multiple Notifications → Fragmented Experience

### Drawbacks of Existing Systems
1. **Fragmentation:** 10+ apps required for complete personal management
2. **Lack of Personalization:** Generic responses, no memory of user patterns
3. **Manual Data Entry:** No automatic extraction from conversational text
4. **No Cross-Module Intelligence:** Apps don't share context or learn from each other
5. **Poor Voice Integration:** Most features require typing/navigation
6. **No Proactive Assistance:** Systems wait for user input, don't anticipate needs
7. **Separation of Voice and Data:** Voice assistants don't deeply integrate with personal databases
8. **No Forgetfulness Tracking:** Systems don't learn what users commonly forget

---

## 3. PROPOSED SYSTEM

### What ROSE Proposes
ROSE is a unified AI personal assistant that:
1. **Understands Natural Language:** Extracts structured data (tasks, expenses, medications) from conversational text
2. **Remembers Everything:** Stores personal facts, preferences, and forgetfulness patterns in semantic memory
3. **Speaks Naturally:** Full-duplex voice calls with speech recognition and synthesis
4. **Proactive Assistance:** Schedules reminders, generates daily briefings, warns about upcoming tasks
5. **Context-Aware:** Uses conversation history and memory to provide personalized responses
6. **Multimodal Input:** Supports text, voice, and file attachments

### How ROSE Solves the Problem
- **Single Interface:** All features accessible via chat or voice
- **Automatic Extraction:** "I need to buy milk tomorrow" → Task created automatically
- **Persistent Memory:** "I always forget my wallet" → Pattern remembered and reminded
- **Voice-First Design:** Hands-free operation for driving, cooking, etc.
- **Proactive Alerts:** "You have a bill due tomorrow" before user asks

### What Makes ROSE Different
1. **Memory-Enabled AI:** Not just responding, but remembering and learning
2. **Voice as Primary Interface:** Voice calls feel like talking to a real assistant
3. **Forgetfulness Tracking:** Specifically addresses recurring forgetfulness
4. **Multilingual Support:** Malayalam, English, Manglish understood
5. **Local-First AI:** Works without cloud dependency (optional cloud for better models)
6. **Domain Convergence:** Tasks, health, finances, schedule all in one system

### Relevance
- **Practical:** Reduces daily cognitive load by automating reminders and tracking
- **User Relevance:** Personalized to individual user patterns and preferences
- **Technical Relevance:** Demonstrates RAG, semantic search, voice AI, full-stack development
- **Social Relevance:** Helps elderly users, people with memory issues, busy professionals
- **Future Relevance:** Foundation for more sophisticated personal AI agents

---

## 4. MODULE ANALYSIS

### Implemented Modules

| Module | Purpose | Target User | Status |
|--------|---------|------------|--------|
| **Authentication** | Login, register, password reset, OTP | All users | FULL |
| **Chat** | Conversational interface with AI | All users | FULL |
| **Voice Call** | Real-time voice interaction with AI | All users | FULL |
| **Tasks** | Create, view, update, complete, delete tasks | All users | FULL |
| **Memory** | Semantic memory storage and retrieval | All users | FULL |
| **Timeline** | Recurring events, daily schedules | All users | FULL |
| **Medications** | Medicine tracking, dosage, reminders | Users with medications | FULL |
| **Expenses** | Income/expense tracking, budgets, analytics | All users | FULL |
| **Shopping** | Product search, shopping lists | All users | FULL |
| **Inventory** | Home inventory tracking, stock status | All users | FULL |
| **Calendar** | Birthdays, anniversaries, appointments | All users | FULL |
| **Bills** | Bill tracking, due date reminders | All users | FULL |
| **News** | Daily news feed, briefing, bookmarks | All users | FULL |
| **Reminders** | Scheduled notifications, check-ins | All users | FULL |
| **Hurry Mode** | Pre-departure checklist aggregation | All users | FULL |
| **Location** | Nearby places search | All users | FULL |
| **Settings** | User preferences, AI configuration | All users | FULL |
| **Onboarding** | Initial setup, permissions | New users | FULL |

### Module Details

#### 1. Authentication Module
- **Files:** `api/auth.py`, `lib/features/auth/`
- **Features:** JWT login, registration, forgot password with OTP, profile management
- **Database:** User, Session tables
- **APIs:** `/api/auth/login`, `/register`, `/forgot-password`, `/verify-otp`, `/reset-password`, `/profile`
- **AI/ML:** None (pure authentication)
- **Status:** FULL

#### 2. Chat Module
- **Files:** `api/chat.py`, `lib/features/chat/`
- **Features:** Conversations, messages, SSE streaming, file upload, export (PDF/DOCX/PPTX)
- **Database:** Conversation, Message tables
- **APIs:** `/api/chat/conversations`, `/messages`, `/send`
- **AI/ML:** Intent classification, entity extraction, RAG with memory
- **Status:** FULL

#### 3. Voice Call Module
- **Files:** `api/voice.py`, `lib/features/voice_call/`
- **Features:** Full-duplex voice, STT (Whisper), TTS (Kokoro), proactive speaking, in-memory buffer
- **Database:** VoiceCallLog table
- **APIs:** `/api/voice/stt`, `/tts`, `/stream-turn`, `/start-call`
- **AI/ML:** Ollama for responses, Whisper for STT, Kokoro for TTS
- **Status:** FULL

#### 4. Tasks Module
- **Files:** `api/modules/tasks.py`, `lib/features/tasks/`
- **Features:** CRUD, priority levels, deadlines, subtasks, recurrence, reminders (24h, 1h, 15min)
- **Database:** Task table
- **APIs:** `/api/modules/tasks` (GET, POST, PATCH, DELETE)
- **AI/ML:** `extract_task()` from conversation text
- **Status:** FULL

#### 5. Memory Module
- **Files:** `api/modules/memory.py`, `core/memory/`, `lib/features/memory/`
- **Features:** Semantic search (ChromaDB), memory reinforcement, forgetfulness patterns
- **Database:** Memory, SemanticMemoryIndex tables
- **APIs:** `/api/modules/memory`, `/semantic-search`
- **AI/ML:** ChromaDB vector search, Ollama embeddings
- **Status:** FULL

#### 6. Expenses Module
- **Files:** `api/modules/expenses.py`, `lib/features/expenses/`
- **Features:** CRUD, categorization, summaries, analytics, monthly budgets
- **Database:** Expense, MonthlyBudget tables
- **APIs:** `/api/modules/expenses`, `/summary`, `/analytics`, `/budgets`
- **AI/ML:** `extract_expense()` from conversation
- **Status:** FULL

#### 7. Medications Module
- **Files:** `api/modules/medications.py`, `lib/features/medications/`
- **Features:** Medicine name, dosage, frequency, time, instructions, notification toggle
- **Database:** Medication table
- **APIs:** `/api/modules/medications`
- **AI/ML:** `extract_medication()` from conversation
- **Status:** FULL

#### 8. Bills Module
- **Files:** `api/modules/bills.py`, `lib/features/bills/`
- **Features:** Bill tracking, due dates, frequency, reminders, pay marking
- **Database:** Bill table
- **APIs:** `/api/modules/bills`
- **AI/ML:** Extraction from conversation
- **Status:** FULL

#### 9. Timeline Module
- **Files:** `api/modules/timeline.py`, `lib/features/timeline/`
- **Features:** Routine events, one-time events, recurrence, location
- **Database:** TimelineEvent table
- **APIs:** `/api/modules/timeline`
- **AI/ML:** Extraction from conversation
- **Status:** FULL

#### 10. Shopping Module
- **Files:** `api/modules/shopping.py`, `lib/features/shopping/`
- **Features:** Product search via DuckDuckGo, shopping list
- **Database:** ShoppingItem table
- **APIs:** `/api/modules/shopping`
- **AI/ML:** None (search only)
- **External:** DuckDuckGo Search API
- **Status:** FULL

#### 11. Inventory Module
- **Files:** `api/modules/inventory.py`, `lib/features/inventory/`
- **Features:** Home inventory CRUD, stock status (in_stock/low/out_of_stock)
- **Database:** InventoryItem table
- **APIs:** `/api/modules/inventory`
- **AI/ML:** Extraction from conversation
- **Status:** FULL

#### 12. Calendar Module
- **Files:** `api/modules/calendar.py`, `lib/features/calendar/`
- **Features:** Birthdays, anniversaries, appointments with reminders
- **Database:** CalendarEvent table
- **APIs:** `/api/modules/calendar`
- **AI/ML:** Extraction from conversation
- **Status:** FULL

#### 13. News Module
- **Files:** `api/modules/news.py`, `lib/features/news/`
- **Features:** RSS feed, categories, briefing, bookmarks, AI Q&A about articles
- **Database:** NewsBookmark table
- **APIs:** `/api/modules/news/*`, `/api/news/*`
- **AI/ML:** HybridLLMClient for ask-ai feature
- **External:** Google News RSS
- **Status:** FULL

#### 14. Reminders Module
- **Files:** `api/modules/reminders.py`, `lib/features/reminders/`
- **Features:** Scheduled reminders, daily check-ins, reminder calls
- **Database:** Reminder table
- **APIs:** `/api/modules/reminders`
- **AI/ML:** Extraction from conversation
- **Status:** FULL

#### 15. Hurry Mode Module
- **Files:** `api/modules/hurry.py`, `lib/features/hurry_mode/`
- **Features:** Pre-departure checklist combining tasks, medications, bills, weather
- **Database:** Task, Medication, Bill (read)
- **APIs:** `/api/modules/hurry`
- **AI/ML:** Ollama generates contextual checklist
- **Status:** FULL

#### 16. Location Module
- **Files:** `api/modules/location.py`
- **Features:** Nearby places search
- **Database:** None
- **APIs:** `/api/modules/location/nearby`
- **AI/ML:** None
- **External:** DuckDuckGo Search
- **Status:** FULL

#### 17. Settings Module
- **Files:** `lib/features/settings/`
- **Features:** AI name, voice selection, wake word, daily check-in, theme toggle
- **Database:** User table (via PATCH /api/auth/profile)
- **APIs:** `/api/auth/profile`
- **AI/ML:** None
- **Status:** FULL

#### 18. Onboarding Module
- **Files:** `lib/features/onboarding/`
- **Features:** Initial preferences setup, permission requests
- **Database:** User table updates
- **APIs:** `/api/auth/profile` (PATCH)
- **AI/ML:** None
- **Status:** FULL

### Partially Implemented Modules

| Module | Status | Notes |
|--------|--------|-------|
| Wake Word Detection | PARTIAL | Service exists, integration with auth flow needs verification |
| File Understanding | PARTIAL | PDF/DOCX parsing exists but UI integration incomplete |

---

## 5. USER ANALYSIS

### User Types

#### 1. Unauthenticated User
- **Access:** Login, Register, Forgot Password screens
- **Capabilities:** Create account, login, reset password
- **Permissions:** None (must authenticate)
- **Auth Required:** No

#### 2. Authenticated User (Standard)
- **Access:** All modules based on navigation
- **Capabilities:** Full CRUD on own data, chat, voice calls, module access
- **Permissions:** Own data only
- **Auth Required:** JWT token

#### 3. System (Internal Actor)
- **Access:** Background schedulers, notifications
- **Capabilities:** Trigger reminders, daily check-ins, proactive alerts
- **Permissions:** User-specific data access

### User-Role Matrix

| Feature | Unauthenticated | Authenticated User |
|---------|------------------|-------------------|
| Login/Register | ✅ | N/A |
| View News | ❌ | ✅ |
| Chat with AI | ❌ | ✅ |
| Voice Call | ❌ | ✅ |
| Manage Tasks | ❌ | ✅ |
| Track Expenses | ❌ | ✅ |
| View Memory | ❌ | ✅ |
| Settings | ❌ | Own settings only |

---

## 6. TECHNOLOGY STACK

### Frontend

| Category | Technology | Version/Notes |
|----------|------------|--------------|
| Framework | Flutter | 3.16.0+ |
| Language | Dart | 3.2.0+ |
| State Management | Riverpod | ^2.5.1 |
| Navigation | GoRouter | ^14.2.7 |
| HTTP Client | Dio | ^5.4.3 |
| WebSocket | web_socket_channel | ^3.0.1 |
| Local Storage | shared_preferences, flutter_secure_storage | Latest |
| UI Animations | flutter_animate | ^4.5.0 |
| Charts | fl_chart | ^0.68.0 |
| Speech-to-Text | speech_to_text | ^7.0.0 |
| Text-to-Speech | flutter_tts | ^4.1.0 |
| Audio Recording | record | ^7.1.1 |
| Audio Playback | audioplayers | ^6.1.0 |
| Permissions | permission_handler | ^11.3.1 |
| Notifications | flutter_local_notifications | ^17.2.3 |
| Location | geolocator, geocoding | Latest |
| Phone/Device | url_launcher, flutter_callkit_incoming, android_intent_plus | Latest |
| Markdown | flutter_markdown | Latest |
| Calendar | table_calendar | Latest |
| File Picker | file_picker | Latest |
| Image Picker | image_picker | Latest |

### Backend

| Category | Technology | Version/Notes |
|----------|------------|--------------|
| Framework | FastAPI | 0.115.0 |
| Server | Uvicorn | 0.30.6 |
| Language | Python | 3.11+ |
| Database | SQLite (dev), PostgreSQL (prod) | aiosqlite, asyncpg |
| ORM | SQLAlchemy | 2.0.35 |
| Authentication | python-jose | JWT tokens |
| API Docs | FastAPI automatic | /docs |
| Task Scheduler | APScheduler | ^3.10.4 |
| Vector DB | ChromaDB | >=1.0.0 (optional) |
| LLM (Local) | Ollama | qwen2.5:7b default |
| LLM (Cloud) | Ollama Cloud, Groq | Optional |
| STT | Whisper | openai-whisper |
| TTS | Kokoro | kokoro-onnx |
| Web Search | DuckDuckGo | duckduckgo-search |
| Document Parsing | reportlab, python-docx, python-pptx | For exports |

### Development Tools

| Category | Tool |
|----------|------|
| IDE (Backend) | VS Code, PyCharm |
| IDE (Frontend) | Android Studio, VS Code |
| Version Control | Git |
| API Testing | curl, Postman |
| Database | SQLite browser, DBeaver |
| Mobile Testing | Android Emulator, Physical device |

---

## 7. COMPLETE ARCHITECTURE

### System Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                              USER                                     │
│                    (Mobile App / Voice)                              │
└────────────────────────────┬────────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────────┐
│                         FRONTEND                                     │
│  ┌─────────┐  ┌─────────┐  ┌─────────┐  ┌─────────────────────┐ │
│  │ Flutter │  │  Voice  │  │  Chat   │  │    Riverpod          │ │
│  │   App   │  │   UI    │  │   UI    │  │  State Management    │ │
│  └────┬────┘  └────┬────┘  └────┬────┘  └──────────┬──────────┘ │
│       │              │            │                     │            │
│       └──────────────┴────────────┴─────────────────────┘            │
│                               │                                       │
│                    ┌──────────▼──────────┐                           │
│                    │   GoRouter Router   │                           │
│                    └──────────┬──────────┘                           │
└───────────────────────────────┼───────────────────────────────────────┘
                                │
                    ┌──────────▼──────────┐
                    │    REST API / SSE   │
                    │   WebSocket Events  │
                    └──────────┬──────────┘
┌───────────────────────────────┼───────────────────────────────────────┐
│                               │          BACKEND                      │
│                    ┌──────────▼──────────┐                           │
│                    │     FastAPI App     │                           │
│                    │  (main.py + routes) │                           │
│                    └──────────┬──────────┘                           │
│                               │                                       │
│       ┌───────────────────────┼───────────────────────┐             │
│       │                       │                       │               │
│  ┌────▼────┐  ┌──────────────▼──────────────┐  ┌────▼────┐        │
│  │  Auth   │  │        Chat / Voice          │  │ Modules │        │
│  │ Router  │  │       /api/chat             │  │ /modules│        │
│  │ /auth   │  │       /api/voice           │  │  /tasks │        │
│  └────┬────┘  └──────────────┬──────────────┘  │  /memory│        │
│       │                       │                   │  /bills │        │
│       │                       │                   │   ...   │        │
│       │         ┌─────────────┴─────────────┐     └────┬────┘        │
│       │         │                           │           │            │
│  ┌────▼─────────▼────┐    ┌────────────────▼───────────▼────┐      │
│  │  Business Logic    │    │         AI / ML Pipeline        │      │
│  │                   │    │                                 │      │
│  │ • Task Manager    │    │  ┌─────────────────────────┐    │      │
│  │ • Expense Tracker │    │  │   HybridLLMClient      │    │      │
│  │ • Memory Engine   │    │  │   (Cloud + Local)      │    │      │
│  │ • Scheduler       │    │  └───────────┬─────────────┘    │      │
│  │ • Notification    │    │              │                  │      │
│  └─────────┬─────────┘    │  ┌───────────▼─────────────┐    │      │
│            │               │  │   Memory Engine          │    │      │
│            │               │  │   • Semantic Search     │    │      │
│            │               │  │   • Conversation Buffer │    │      │
│            │               │  │   • System Prompt       │    │      │
│            │               │  └───────────┬─────────────┘    │      │
│            │               │              │                    │      │
│            │               │  ┌───────────▼─────────────┐    │      │
│            │               │  │   Extractors           │    │      │
│            │               │  │   • Tasks              │    │      │
│            │               │  │   • Expenses           │    │      │
│            │               │  │   • Medications        │    │      │
│            │               │  │   • Memories           │    │      │
│            │               │  └───────────────────────┘    │      │
│            │               └──────────────────────────────────┘      │
│            │                                                           │
│  ┌─────────▼─────────────────────────────────────────────────┐       │
│  │                      DATA LAYER                            │       │
│  │                                                          │       │
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────────┐  │       │
│  │  │  SQLite /   │  │  ChromaDB   │  │  File Storage  │  │       │
│  │  │  PostgreSQL │  │  (Vectors)  │  │  (Static)     │  │       │
│  │  └─────────────┘  └─────────────┘  └─────────────────┘  │       │
│  └──────────────────────────────────────────────────────────┘       │
│                                                                     │
│  ┌──────────────────────────────────────────────────────────────┐   │
│  │                    EXTERNAL SERVICES                          │   │
│  │  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌────────────┐  │   │
│  │  │ Ollama   │  │ Whisper  │  │  Kokoro  │  │ SMTP/Gmail │  │   │
│  │  │ (Local)  │  │   STT    │  │   TTS    │  │   Email   │  │   │
│  │  └──────────┘  └──────────┘  └──────────┘  └────────────┘  │   │
│  └──────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────┘
```

### Data Flow

#### 1. User Sends Message (Text)
```
User types message
       ↓
Flutter sends POST /api/chat/send
       ↓
FastAPI receives → Chat Router
       ↓
Extract intent with HybridLLMClient.classify_intent()
       ↓
[If CREATE] → Extract entities (extract_task, etc.)
       ↓
Retrieve memory context (semantic search)
       ↓
Build system prompt with memory + conversation
       ↓
Generate response via LLM (streaming SSE)
       ↓
AI response streamed back to Flutter
       ↓
Display in Chat UI
```

#### 2. Voice Call Flow
```
User taps Voice Call button
       ↓
Flutter opens VoiceCallScreen
       ↓
Request microphone permission
       ↓
WebSocket connection established
       ↓
User speaks → Flutter records audio
       ↓
Audio chunks sent to /api/voice/stream-turn
       ↓
Backend: Whisper STT → LLM → Kokoro TTS
       ↓
TTS audio streamed back
       ↓
Flutter plays audio through earpiece/speaker
       ↓
User can interrupt mid-speech (barge-in)
       ↓
Call ends → Transcript saved
```

#### 3. Memory Retrieval Flow
```
User asks about past preference
       ↓
Chat Module queries Memory Engine
       ↓
Semantic search in ChromaDB (if available)
       ↓
Fallback to SQL LIKE search
       ↓
Memories retrieved and ranked by reinforcement_count
       ↓
Memories injected into system prompt
       ↓
LLM generates contextual response
```

### API Communication

| Endpoint Type | Protocol | Usage |
|---------------|----------|-------|
| REST | HTTP/JSON | CRUD operations, module APIs |
| SSE | Server-Sent Events | Chat streaming, voice response |
| WebSocket | ws:// | Real-time notifications, call events |

---

## 8. DATABASE ANALYSIS

### Database: SQLite (Development) / PostgreSQL (Production)

#### Tables

| Table | Purpose | Key Fields |
|-------|---------|------------|
| users | User accounts | id, email, username, hashed_password, preferences |
| conversations | Chat threads | id, user_id, title |
| messages | Chat messages | id, conversation_id, role, content, reply_to_id |
| memories | User facts/preferences | id, user_id, content, type, category, reinforce_count |
| semantic_memory_index | ChromaDB reference | id, memory_id, chroma_id |
| tasks | To-do items | id, user_id, title, status, priority, deadline, subtasks |
| medications | Medicine tracking | id, user_id, name, dosage, time, frequency |
| expenses | Expense records | id, user_id, amount, category, date, merchant |
| inventory_items | Home inventory | id, user_id, name, status, quantity |
| calendar_events | Events | id, user_id, title, date, type, reminders |
| bills | Bill tracking | id, user_id, name, amount, due_date, is_paid |
| reminders | Scheduled alerts | id, user_id, title, time, status |
| shopping_items | Shopping list | id, user_id, title, status, deadline |
| timeline_events | Recurring events | id, user_id, title, recurrence, start_time |
| notifications | Outbound alerts | id, user_id, title, scheduled_for |
| monthly_budgets | Budget tracking | id, user_id, month, category, amount |
| news_bookmarks | Saved articles | id, user_id, article_id |
| voice_call_logs | Call history | id, caller_id, receiver_id, duration |
| profiles | Extended profile | id, user_id, bio, address, occupation |
| preferences | Key-value settings | id, user_id, key, value |
| sessions | Auth sessions | id, user_id, token_hash |
| habits | Behavior patterns | id, user_id, title, frequency |
| routines | Scheduled routines | id, user_id, title, schedule |
| forgetfulness_patterns | Forget reminders | id, user_id, item, context, frequency |
| contacts | User contacts | id, user_id, name, phone, email |

### Database Relationships

```
users (1) ──────< (N) conversations
users (1) ──────< (N) messages
users (1) ──────< (N) memories
users (1) ──────< (N) tasks
users (1) ──────< (N) medications
users (1) ──────< (N) expenses
users (1) ──────< (N) inventory_items
users (1) ──────< (N) calendar_events
users (1) ──────< (N) bills
users (1) ──────< (N) reminders
users (1) ──────< (N) shopping_items
users (1) ──────< (N) timeline_events
users (1) ──────< (N) notifications
users (1) ──────< (N) monthly_budgets
users (1) ──────< (N) news_bookmarks
users (1) ──────< (N) voice_call_logs
users (1) ──────< (1) profiles
users (1) ──────< (N) preferences
users (1) ──────< (N) sessions
users (1) ──────< (N) habits
users (1) ──────< (N) routines
users (1) ──────< (N) forgetfulness_patterns
users (1) ──────< (N) contacts

conversations (1) ──────< (N) messages
memories (1) ──────< (1) semantic_memory_index
tasks (1) ──────< (N) timeline_events (via related_task_id)
```

### Schema Design Assessment

**Normalization:** The database design appears to be **3NF normalized** with:
- Clear primary keys (UUID strings)
- Proper foreign key relationships
- No redundant data
- Appropriate use of indexes

**Design Strengths:**
- Comprehensive user data model
- Separate tables for different entity types
- Support for both SQL and vector search
- Clear relationships

**Potential Concerns (for future):**
- No explicit auditing (created_at, updated_at not on all tables)
- Some tables lack indexes on frequently queried foreign keys
- No soft-delete mechanism

---

## 9. ER DIAGRAM SPECIFICATION

### Entities and Attributes

#### User
```
Entity: users
Attributes:
  - id (PK, String)
  - full_name (String)
  - username (String, Unique)
  - email (String, Unique)
  - hashed_password (String)
  - is_onboarded (Boolean)
  - ai_name (String, default="Rose")
  - user_nickname (String, nullable)
  - voice_id (String)
  - voice_speed (Float)
  - wake_word (String)
  - wake_word_enabled (Boolean)
  - daily_checkin_enabled (Boolean)
  - daily_checkin_time (String)
  - read_aloud_reply (Boolean)
  - created_at (DateTime)
  - updated_at (DateTime)
```

#### Conversation
```
Entity: conversations
Attributes:
  - id (PK, String)
  - user_id (FK → users.id)
  - title (String)
  - created_at (DateTime)
  - updated_at (DateTime)
Relationships: belongs_to User, has_many Messages
```

#### Message
```
Entity: messages
Attributes:
  - id (PK, String)
  - conversation_id (FK → conversations.id)
  - role (String: "user"/"assistant")
  - type (String: "text"/"voice"/"file"/"image")
  - content (Text)
  - audio_url (String, nullable)
  - file_url (String, nullable)
  - reply_to_id (String, nullable)
  - reply_to_content (Text, nullable)
  - created_at (DateTime)
Relationships: belongs_to Conversation
```

#### Task
```
Entity: tasks
Attributes:
  - id (PK, String)
  - user_id (FK → users.id)
  - title (String)
  - description (Text, nullable)
  - priority (String: "low"/"medium"/"high"/"urgent")
  - status (String: "active"/"completed"/"pending")
  - category (String, nullable)
  - deadline (DateTime, nullable)
  - subtasks (JSON)
  - progress (Integer)
  - is_recurring (Boolean)
  - recurrence_rule (String, nullable)
  - reminder_24h_sent (Boolean)
  - reminder_1h_sent (Boolean)
  - reminder_15m_sent (Boolean)
  - completed_at (DateTime, nullable)
  - created_at (DateTime)
  - updated_at (DateTime)
Relationships: belongs_to User
```

#### Memory
```
Entity: memories
Attributes:
  - id (PK, String)
  - user_id (FK → users.id)
  - content (Text)
  - type (String: "pattern"/"fact"/"preference"/etc.)
  - category (String)
  - reinforce_count (Integer, default=1)
  - source (String: "chat"/"call"/"extraction")
  - saved_at (DateTime)
  - updated_at (DateTime)
Relationships: belongs_to User, has_one SemanticMemoryIndex
```

#### Expense
```
Entity: expenses
Attributes:
  - id (PK, String)
  - user_id (FK → users.id)
  - amount (Float)
  - currency (String, default="INR")
  - category (String)
  - description (String)
  - date (DateTime)
  - merchant (String, nullable)
  - payment_method (String, nullable)
  - source (String)
  - created_at (DateTime)
Relationships: belongs_to User
```

#### Medication
```
Entity: medications
Attributes:
  - id (PK, String)
  - user_id (FK → users.id)
  - name (String)
  - dosage (String)
  - time (String: "HH:MM")
  - frequency (String)
  - days (String, nullable)
  - start_date (DateTime, nullable)
  - end_date (DateTime, nullable)
  - instructions (Text, nullable)
  - notifications_enabled (Boolean)
  - call_reminders (Boolean)
  - created_at (DateTime)
Relationships: belongs_to User
```

### Cardinality

| Relationship | Type | Description |
|--------------|------|-------------|
| User → Conversation | 1:N | One user has many conversations |
| User → Task | 1:N | One user has many tasks |
| User → Memory | 1:N | One user has many memories |
| User → Expense | 1:N | One user has many expenses |
| User → Medication | 1:N | One user has many medications |
| User → Bill | 1:N | One user has many bills |
| User → Reminder | 1:N | One user has many reminders |
| Conversation → Message | 1:N | One conversation has many messages |
| Memory → SemanticIndex | 1:1 | One memory has one semantic index |

---

## 10. CLASS DIAGRAM ANALYSIS

### Backend Classes

#### 1. FastAPI Application
```python
class RoseApp:
  - main.py creates FastAPI app
  - Registers all routers
  - Initializes database
  - Sets up CORS middleware
  - Configures exception handlers
```

#### 2. Auth Module (api/auth.py)
```python
class AuthRouter:
  - POST /login
  - POST /register
  - POST /forgot-password
  - POST /verify-otp
  - POST /reset-password
  - GET /profile
  - PATCH /profile

class UserManager:
  - hash_password()
  - verify_password()
  - create_token()
  - get_current_user()

class OTPManager:
  - generate_otp()
  - store_otp()
  - verify_otp()
  - clear_otp()
  - send_otp_email()
```

#### 3. Chat Module (api/chat.py)
```python
class ChatRouter:
  - GET /conversations
  - POST /conversations
  - PATCH /conversations/{id}
  - DELETE /conversations/{id}
  - GET /messages
  - POST /send (SSE streaming)
  - POST /upload
  - POST /export

class MessageProcessor:
  - process_message()
  - extract_intent()
  - generate_response()
  - stream_sse()
```

#### 4. Voice Module (api/voice.py)
```python
class VoiceRouter:
  - POST /stt
  - POST /tts
  - POST /start-call
  - POST /stream-turn (full-duplex)
  - POST /proactive-speak

class VoiceEngine:
  - process_audio_stream()
  - detect_speech()
  - endpoint_detection()
  - generate_response()
  - synthesize_speech()
```

#### 5. Modules Package (api/modules/)
```python
class TaskManager:
  - get_tasks()
  - create_task()
  - update_task()
  - delete_task()

class MemoryManager:
  - get_memories()
  - search_semantic()
  - add_memory()
  - delete_memory()

class ExpenseManager:
  - get_expenses()
  - create_expense()
  - get_summary()
  - get_analytics()

class MedicationManager:
  - get_medications()
  - create_medication()
  - update_medication()
  - delete_medication()

# Similar for: bills, timeline, inventory, calendar, reminders, shopping, news, hurry, location
```

#### 6. LLM Integration (core/llm/)
```python
class HybridLLMClient:
  - chat()
  - stream()
  - generate()
  - route_stream()
  - route_generate()

class OllamaClient:
  - chat()
  - generate()
  - embed()

class WebSearch:
  - should_web_search()
  - search_web()
  - search_ddg()
  - search_wikipedia()
```

#### 7. Memory Engine (core/memory/)
```python
class MemoryEngine:
  - build_system_prompt()
  - get_context()
  - inject_memories()

class SemanticEngine:
  - search()
  - get_relevant()
  - format_memories()

class SemanticMemory:
  - add()
  - search()
  - delete()
  - reindex()
```

#### 8. Extractors (core/extractor/)
```python
class RoseExtractor:
  - classify_intent()
  - extract_task()
  - extract_memory()
  - extract_expense()
  - extract_medication()
  - extract_all()
```

#### 9. STT/TTS (core/stt/, core/tts/)
```python
class WhisperSTT:
  - transcribe()
  - transcribe_file()

class KokoroTTS:
  - synthesize()
  - synthesize_stream()
```

#### 10. Scheduler (core/scheduler/)
```python
class TaskScheduler:
  - schedule_call()
  - schedule_cron()
  - schedule_task_reminders()
  - _execute_call()
```

### Frontend Classes/Providers

#### 1. Main App
```dart
class RoseApp extends ConsumerStatefulWidget
class _RoseAppState
  - initState()
  - _listenToCallKitEvents()
```

#### 2. Router
```dart
class AppRouter:
  - goRouter configuration
  - Route definitions
```

#### 3. Auth Provider (Riverpod)
```dart
class AuthNotifier extends AsyncNotifier<AuthState>
  - login()
  - register()
  - forgotPassword()
  - verifyOtp()
  - resetPassword()
  - updatePreferences()
  - logout()
```

#### 4. Chat Provider (Riverpod)
```dart
class ConversationsNotifier extends AsyncNotifier
  - createConversation()
  - renameConversation()
  - deleteConversation()

class MessagesNotifier extends FamilyAsyncNotifier
  - sendTextMessage()
  - sendVoiceMessage()
  - sendFileMessage()
  - exportConversation()
```

#### 5. Services
```dart
class NotificationService
class LocationService
class WakeWordService
class VoiceCallService
class DeviceIntentService
class EventBusService
```

---

## 11. USE CASE DIAGRAM ANALYSIS

### Actors

| Actor | Description |
|-------|-------------|
| User | Primary actor - interacts with all features |
| AI Assistant (ROSE) | System actor - provides responses and actions |
| External Services | System actor - provides web search, news, weather |
| Task Scheduler | System actor - triggers scheduled notifications |
| Notification Service | System actor - sends push notifications |

### Use Cases

#### Authentication
| Use Case | Description |
|----------|-------------|
| UC-1: Register | User creates new account |
| UC-2: Login | User authenticates with email/password |
| UC-3: Forgot Password | User requests OTP via email |
| UC-4: Verify OTP | User enters 6-digit code |
| UC-5: Reset Password | User sets new password |
| UC-6: Update Profile | User changes preferences |

#### Chat
| Use Case | Description |
|----------|-------------|
| UC-10: Send Message | User sends text message to AI |
| UC-11: View Conversation | User views chat history |
| UC-12: Create Conversation | User starts new chat thread |
| UC-13: Delete Conversation | User removes chat history |
| UC-14: Export Chat | User exports conversation as PDF/DOCX |
| UC-15: Attach File | User uploads file to chat |

#### Voice
| Use Case | Description |
|----------|-------------|
| UC-20: Start Voice Call | User initiates voice conversation |
| UC-21: Speak to AI | User speaks, AI responds via voice |
| UC-22: Interrupt AI | User barge-in to stop AI speech |
| UC-23: End Call | User terminates voice call |

#### Tasks
| Use Case | Description |
|----------|-------------|
| UC-30: Create Task | User creates task (manual or via chat) |
| UC-31: View Tasks | User lists all tasks |
| UC-32: Update Task | User modifies task details |
| UC-33: Complete Task | User marks task done |
| UC-34: Delete Task | User removes task |

#### Memory
| Use Case | Description |
|----------|-------------|
| UC-40: Add Memory | User shares personal fact |
| UC-41: Search Memory | User queries semantic memory |
| UC-42: Delete Memory | User removes memory |

#### Expenses
| Use Case | Description |
|----------|-------------|
| UC-50: Log Expense | User records expense |
| UC-51: View Expenses | User sees expense list |
| UC-52: Set Budget | User defines monthly budget |
| UC-53: View Analytics | User sees spending charts |

#### Medications
| Use Case | Description |
|----------|-------------|
| UC-60: Add Medication | User adds medicine |
| UC-61: View Medications | User lists medicines |
| UC-62: Update Medication | User changes dosage/time |

#### Other Modules
| Use Case | Description |
|----------|-------------|
| UC-70: Manage Bills | Add, view, mark paid |
| UC-71: Manage Calendar | Add events, view calendar |
| UC-72: Manage Inventory | Track home items |
| UC-73: Search Shopping | Search products |
| UC-74: View News | Read news feed |
| UC-75: Generate Briefing | Get daily news summary |
| UC-76: Start Hurry Mode | Get leaving checklist |
| UC-77: Find Nearby | Search nearby places |

### Use Case Diagram Structure

```
                    ┌─────────────────────────────────────────────────────────────┐
                    │                      ROSE System                              │
                    │                                                              │
                    │   ┌──────────────┐                     ┌──────────────────┐    │
    ┌─────────┐    │   │   Chat UC    │                     │   Voice Call UC   │    │
    │         │    │   │ - Send Msg  │                     │ - Start Call     │    │
    │  USER   │────│   │ - View Hist │                     │ - Speak/Listen   │    │
    │         │    │   │ - Export    │                     │ - Interrupt       │    │
    └─────────┘    │   └──────────────┘                     │ - End Call        │    │
                    │                                       └──────────────────┘    │
                    │                                                              │
                    │   ┌──────────────┐                     ┌──────────────────┐    │
                    │   │  Task UC     │                     │    Memory UC      │    │
                    │   │ - Create     │                     │ - Add Memory     │    │
                    │   │ - View       │                     │ - Search         │    │
                    │   │ - Complete   │                     │ - Delete         │    │
                    │   │ - Delete     │                     └──────────────────┘    │
                    │   └──────────────┘                                             │
                    │                                                              │
                    │   ┌──────────────┐                     ┌──────────────────┐    │
                    │   │ Expense UC   │                     │  Medication UC   │    │
                    │   │ - Log Exp   │                     │ - Add Med        │    │
                    │   │ - View      │                     │ - View List      │    │
                    │   │ - Analytics │                     │ - Update         │    │
                    │   └──────────────┘                     └──────────────────┘    │
                    │                                                              │
                    │   ┌──────────────┐                     ┌──────────────────┐    │
                    │   │  News UC     │                     │   Hurry Mode UC   │    │
                    │   │ - View Feed │                     │ - Get Checklist  │    │
                    │   │ - Bookmark  │                     └──────────────────┘    │
                    │   │ - Briefing  │                                             │
                    │   └──────────────┘                                             │
                    │                                                              │
                    │                    ┌────────────────────────┐                  │
                    │                    │  AI Assistant (ROSE)    │                  │
                    │                    │ - Respond to queries   │                  │
                    │                    │ - Extract entities      │                  │
                    │                    │ - Generate speech       │                  │
                    │                    │ - Proactive alerts     │                  │
                    │                    └────────────────────────┘                  │
                    │                                                              │
                    │                    ┌────────────────────────┐                  │
                    │                    │    Task Scheduler      │                  │
                    │                    │ - Send reminders        │                  │
                    │                    │ - Daily check-in call  │                  │
                    │                    │ - Medication alerts     │                  │
                    │                    └────────────────────────┘                  │
                    └─────────────────────────────────────────────────────────────┘
```

---

## 12. DATA FLOW DIAGRAM

### Context-Level DFD (Level 0)

```
                            ┌─────────────────────────────────────────────┐
                            │                                             │
    ┌─────────┐             │                                             │
    │         │             │              ROSE SYSTEM                     │
    │  USER   │────────────│                                             │
    │         │   Text/    │                                             │
    └─────────┘   Voice    │   ┌───────────────────────────────────┐    │
                            │   │                                   │    │
                            │   │     1. Process User Input        │    │
                            │   │        - Intent Classification   │    │
                            │   │        - Entity Extraction      │    │
                            │   │        - Memory Retrieval       │    │
                            │   │                                   │    │
                            │   └───────────────┬───────────────────┘    │
                            │                   │                          │
                            │                   ▼                          │
                            │   ┌───────────────────────────────────┐    │
                            │   │                                   │    │
                            │   │     2. AI Processing             │    │
                            │   │        - LLM Response           │    │
                            │   │        - Semantic Search        │    │
                            │   │        - Web Search (if needed) │    │
                            │   │                                   │    │
                            │   └───────────────┬───────────────────┘    │
                            │                   │                          │
                            │                   ▼                          │
                            │   ┌───────────────────────────────────┐    │
                            │   │                                   │    │
                            │   │     3. Data Storage              │    │
                            │   │        - SQLite (structured)    │    │
                            │   │        - ChromaDB (vectors)     │    │
                            │   │                                   │    │
                            │   └───────────────┬───────────────────┘    │
                            │                   │                          │
                            │                   ▼                          │
                            │   ┌───────────────────────────────────┐    │
                            │   │                                   │    │
                            │   │     4. Response Generation      │    │
                            │   │        - Text response           │    │
                            │   │        - Voice synthesis         │    │
                            │   │        - Notifications          │    │
                            │   │                                   │    │
                            │   └───────────────┬───────────────────┘    │
                            │                   │                          │
                            └───────────────────┼──────────────────────────┘
                                                │
                                                ▼
                            ┌─────────────────────────────────────────────┐
                            │                                             │
                            │            EXTERNAL SERVICES               │
                            │                                             │
                            │   ┌─────────┐  ┌─────────┐  ┌─────────┐   │
                            │   │ Ollama │  │ DuckDuck│  │ Google  │   │
                            │   │  LLM   │  │   Go    │  │  News   │   │
                            │   └─────────┘  └─────────┘  └─────────┘   │
                            │                                             │
                            │   ┌─────────┐  ┌─────────┐  ┌─────────┐   │
                            │   │ Whisper │  │ Kokoro  │  │  SMTP   │   │
                            │   │   STT   │  │   TTS   │  │  Email  │   │
                            │   └─────────┘  └─────────┘  └─────────┘   │
                            │                                             │
                            └─────────────────────────────────────────────┘
```

### Level-1 DFD - Chat Module

```
User Input (Message)
        │
        ▼
┌───────────────────┐
│  Intent          │
│  Classifier      │◄── Memory Context
│  (HybridLLM)    │
└────────┬────────┘
         │
         ▼
┌───────────────────┐
│  Entity          │
│  Extractor       │
│  (RoseExtractor)│
└────────┬────────┘
         │
         ├──┬──────────────────┐
         │  │                  │
         ▼  ▼                  ▼
┌───────────┐ ┌───────────┐ ┌───────────┐
│ Create    │ │ Read     │ │ Other     │
│ Task/     │ │ Query    │ │ Action    │
│ Expense/  │ │ Memory/  │ │ (Weather/ │
│ Med/      │ │ List     │ │  News/    │
│ Bill      │ │ Tasks    │ │  etc.)    │
└─────┬─────┘ └─────┬─────┘ └─────┬─────┘
      │               │               │
      ▼               ▼               ▼
┌─────────────────────────────────────────────┐
│           SQLite Database                    │
│  (Tasks, Memories, Expenses, Medications)   │
└─────────────────────────────────────────────┘
      │
      ▼
┌─────────────────────────────────────────────┐
│           LLM Response Generator             │
│        (HybridLLMClient + Memory)            │
└─────────────────────────────────────────────┘
      │
      ▼
User Output (AI Response via SSE)
```

---

## 13. UI/FORM DESIGN ANALYSIS

### Implemented Screens

| Screen | File | Status | Purpose |
|--------|------|--------|---------|
| Splash | splash_screen.dart | FULL | App launch with logo |
| Login | login_screen.dart | FULL | Email/password authentication |
| Register | register_screen.dart | FULL | New user signup |
| Forgot Password | forgot_password_screen.dart | FULL | OTP-based reset |
| Preferences | preferences_screen.dart | FULL | AI name, voice, wake word setup |
| Permissions | permissions_screen.dart | FULL | Microphone, location, notifications |
| Chat | chat_screen.dart | FULL | Main messaging interface |
| Voice Call | voice_call_screen.dart | FULL | Full-duplex voice interaction |
| Tasks | tasks_screen.dart | FULL | Task management UI |
| Memory | memory_screen.dart | FULL | Memory search and management |
| Timeline | timeline_screen.dart | FULL | Event timeline |
| Medications | medications_screen.dart | FULL | Medicine tracking |
| Expenses | expenses_screen.dart | FULL | Expense logging and charts |
| Shopping | shopping_screen.dart | FULL | Product search |
| Inventory | inventory_screen.dart | FULL | Home inventory |
| Calendar | calendar_screen.dart | FULL | Events and birthdays |
| Bills | bills_screen.dart | FULL | Bill tracking |
| News | news_screen.dart | FULL | News feed |
| Reminders | reminders_screen.dart | FULL | Scheduled alerts |
| Hurry Mode | hurry_mode_screen.dart | FULL | Pre-departure checklist |
| Settings | settings_screen.dart | FULL | User preferences |

### Navigation Structure

```
Splash Screen
    │
    ▼
┌─────────────────┐
│  Auth Flow      │──── Not logged in
│  (Login/Reg)   │
└────────┬────────┘
         │ Logged in
         ▼
┌─────────────────┐
│  Onboarding     │──── Not onboarded
│  (If needed)   │
└────────┬────────┘
         │ Complete
         ▼
┌─────────────────────────────────────────────────┐
│                                                 │
│   ┌──────────────┐     ┌──────────────┐      │
│   │   Chat UI    │     │   Drawer     │      │
│   │  (Main Hub)  │◄────│  Navigation │      │
│   └──────────────┘     └──────────────┘      │
│         │                     │                │
│         │ Call Button         │                │
│         ▼                     │                │
│   ┌──────────────┐           │                │
│   │ Voice Call  │           │                │
│   │   Screen    │           │                │
│   └──────────────┘           │                │
│                               │                │
│   Drawer Items:               │                │
│   ├── Tasks                  │                │
│   ├── Memory                 │                │
│   ├── Timeline               │                │
│   ├── Medications            │                │
│   ├── Expenses               │                │
│   ├── Shopping               │                │
│   ├── Inventory             │                │
│   ├── Calendar              │                │
│   ├── Bills                 │                │
│   ├── News                  │                │
│   ├── Reminders             │                │
│   ├── Hurry Mode            │                │
│   ├── Settings              │                │
│   └── Logout                │                │
│                                                 │
└─────────────────────────────────────────────────┘
```

### Key UI Components

| Component | Location | Description |
|-----------|----------|-------------|
| GlassCard | glass_widgets.dart | Frosted glass effect card |
| GlassButton | glass_widgets.dart | Gradient button with glass effect |
| ModuleScaffold | module_scaffold.dart | Standard wrapper for feature screens |
| MainDrawer | main_drawer.dart | Navigation drawer |
| TypingIndicator | typing_indicator.dart | Animated "AI is typing..." |
| AnimatedGradientBackground | app_theme.dart | Gradient background wrapper |
| WakeWordWrapper | wake_word_wrapper.dart | Wraps app for wake word detection |

---

## 14. FUNCTIONALITY INVENTORY

### Core Features

| Feature | Status | Implementation |
|---------|--------|----------------|
| User Registration | ✅ FULL | Email, username, password with validation |
| User Login | ✅ FULL | Email/username + password, JWT tokens |
| Password Reset | ✅ FULL | SMTP OTP email flow |
| Profile Management | ✅ FULL | AI name, voice, wake word settings |
| Conversation Management | ✅ FULL | Create, rename, delete, list conversations |
| Message History | ✅ FULL | Per-conversation message storage |
| Real-time Chat | ✅ FULL | SSE streaming responses |
| Voice Messages | ✅ FULL | Audio recording and playback |
| File Attachments | ✅ FULL | PDF, DOCX, PPTX, images |
| Chat Export | ✅ FULL | PDF, DOCX, PPTX export |

### AI/Extraction Features

| Feature | Status | Implementation |
|---------|--------|----------------|
| Intent Classification | ✅ FULL | classify_intent() in rose_extractor.py |
| Task Extraction | ✅ FULL | extract_task() from natural language |
| Expense Extraction | ✅ FULL | extract_expense() from conversation |
| Medication Extraction | ✅ FULL | extract_medication() from conversation |
| Memory Extraction | ✅ FULL | extract_memory_items() with regex + LLM |
| Calendar Extraction | ✅ FULL | extract_calendar_event() |
| Bill Extraction | ✅ FULL | extract_bill() |
| Shopping Extraction | ✅ FULL | extract_shopping() |
| Timeline Extraction | ✅ FULL | extract_timeline_event() |
| Web Search Grounding | ✅ FULL | should_web_search() + search_web() |

### Task Management Features

| Feature | Status | Implementation |
|---------|--------|----------------|
| Create Task | ✅ FULL | Via chat or UI |
| View Tasks | ✅ FULL | Filter by status |
| Update Task | ✅ FULL | Edit details |
| Complete Task | ✅ FULL | Mark as done |
| Delete Task | ✅ FULL | Remove permanently |
| Task Priority | ✅ FULL | low/medium/high/urgent |
| Task Deadline | ✅ FULL | Date/time picker |
| Subtasks | ✅ FULL | JSON subtasks array |
| Recurrence | ✅ FULL | is_recurring flag |
| Progress Tracking | ✅ FULL | percentage field |
| Reminders | ✅ FULL | T-24h, T-1h, T-15min |

### Memory Features

| Feature | Status | Implementation |
|---------|--------|----------------|
| Add Memory | ✅ FULL | From conversation |
| Semantic Search | ✅ FULL | ChromaDB integration |
| Lexical Fallback | ✅ FULL | SQL LIKE search |
| Memory Reinforcement | ✅ FULL | reinforce_count increment |
| Forgetfulness Patterns | ✅ FULL | Separate table |
| Memory Categories | ✅ FULL | pattern/fact/preference/etc. |

### Expense Features

| Feature | Status | Implementation |
|---------|--------|----------------|
| Log Expense | ✅ FULL | Amount, category, description |
| View Expenses | ✅ FULL | List with filters |
| Expense Categories | ✅ FULL | Food/Transport/Shopping/etc. |
| Date Filtering | ✅ FULL | Daily/weekly/monthly |
| Budget Setting | ✅ FULL | MonthlyBudget table |
| Analytics | ✅ FULL | Category breakdown |
| Summary | ✅ FULL | Total spending |

### Medication Features

| Feature | Status | Implementation |
|---------|--------|----------------|
| Add Medication | ✅ FULL | Name, dosage, frequency |
| View Medications | ✅ FULL | List all |
| Update Medication | ✅ FULL | Edit details |
| Delete Medication | ✅ FULL | Remove |
| Notifications Toggle | ✅ FULL | Enable/disable |
| Time Tracking | ✅ FULL | HH:MM format |
| Instructions | ✅ FULL | With food, etc. |

### Other Module Features

| Feature | Status | Implementation |
|---------|--------|----------------|
| Bill Tracking | ✅ FULL | CRUD + mark paid |
| Calendar Events | ✅ FULL | Birthdays/appointments |
| Timeline Events | ✅ FULL | Recurring routines |
| Inventory Tracking | ✅ FULL | Stock status |
| Shopping Search | ✅ FULL | DuckDuckGo |
| News Feed | ✅ FULL | Google News RSS |
| Morning Briefing | ✅ FULL | AI-generated summary |
| Hurry Mode | ✅ FULL | Aggregated checklist |
| Nearby Search | ✅ FULL | Location-based |
| Scheduled Reminders | ✅ FULL | APScheduler |

### Voice Features

| Feature | Status | Implementation |
|---------|--------|----------------|
| Voice Input (STT) | ✅ FULL | Whisper model |
| Voice Output (TTS) | ✅ FULL | Kokoro TTS |
| Real-time Streaming | ✅ FULL | /stream-turn endpoint |
| Barge-in | ✅ FULL | Interrupt AI mid-speech |
| Proactive Speaking | ✅ FULL | AI-initiated speech |
| Earpiece/Speaker | ✅ FULL | Audio routing |
| Echo Cancellation | ✅ FULL | 400ms tail guard |
| Wake Word Detection | ⚠️ PARTIAL | Service exists, integration TBD |
| Continuous Listening | ✅ FULL | _isListeningContinuously |

---

## 15. AI FUNCTIONALITY ANALYSIS

### AI Pipeline

#### 1. Intent Detection Flow
```
User Input
    │
    ▼
HybridLLMClient.classify_intent()
    │
    ├── intent: "task" | "memory" | "expense" | ...
    ├── action: "CREATE" | "READ" | "UPDATE" | "DELETE"
    ├── is_read_only: boolean
    └── confidence: 0.0-1.0
```

#### 2. Entity Extraction Flow
```
Classified Intent
    │
    ▼
RoseExtractor.extract_<type>()
    │
    ├── extract_task() → title, description, priority, deadline
    ├── extract_expense() → amount, category, description
    ├── extract_medication() → name, dosage, frequency
    └── extract_memory_items() → content, type, category
```

#### 3. Memory Retrieval Flow
```
Query Input
    │
    ▼
SemanticEngine.search()
    │
    ├── ChromaDB vector search (if available)
    ├── Fallback: SQL LIKE search
    └── Relevance ranking by reinforce_count
```

#### 4. Response Generation Flow
```
User Message + Memory Context
    │
    ▼
MemoryEngine.build_system_prompt()
    │
    ├── Inject relevant memories
    ├── Inject conversation history
    └── Add web search results (if needed)
    │
    ▼
HybridLLMClient.chat()
    │
    ├── Try Ollama Cloud (if key + internet)
    ├── Try Groq (if key + internet)
    └── Fallback: Local Ollama
    │
    ▼
Streaming SSE Response
```

### AI Models Used

| Model | Provider | Purpose | Location |
|-------|---------|---------|----------|
| qwen2.5:7b | Ollama (Local) | Primary LLM | core/llm/llm_client.py |
| gpt-oss:120b | Ollama Cloud | Cloud LLM (configurable) | core/llm/provider_router.py |
| llama-3.3-70b-versatile | Groq | Fast cloud LLM | core/llm/provider_router.py |
| nomic-embed-text | Ollama | Embeddings | core/memory/semantic_memory.py |
| Whisper base | OpenAI | Speech-to-Text | core/stt/whisper_stt.py |
| Kokoro | Local | Text-to-Speech | core/tts/kokoro_tts.py |

### Web Search Grounding

```
should_web_search(query) → boolean
    │
    ▼
search_web(query) → "WEB SEARCH RESULTS:\n..."
    │
    ├── DuckDuckGo search
    ├── Wikipedia lookup
    └── News search
    │
    ▼
Injected into system prompt for factual queries
```

---

## 16. VOICE SYSTEM ANALYSIS

### Voice Pipeline Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                     VOICE CALL FLOW                              │
│                                                                  │
│  User Speech                                                       │
│      │                                                             │
│      ▼                                                             │
│  ┌────────────────────────────────────────────────────────────┐  │
│  │              Flutter VoiceCallScreen                        │  │
│  │   - AudioRecorder captures PCM chunks                       │  │
│  │   - 16kHz, mono, 16-bit                                  │  │
│  │   - Chunk size: 2048 bytes (~64ms)                      │  │
│  └────────────────────────────────────────────────────────────┘  │
│      │                                                             │
│      │ WebSocket / HTTP POST                                     │
│      ▼                                                             │
│  ┌────────────────────────────────────────────────────────────┐  │
│  │              /api/voice/stream-turn                        │  │
│  │                                                              │  │
│  │   ┌──────────────────────────────────────────────────┐    │  │
│  │   │            Voice Processing Pipeline                 │    │  │
│  │   │                                                      │    │  │
│  │   │   1. VAD (Voice Activity Detection)               │    │  │
│  │   │      - Energy-based detection                      │    │  │
│  │   │      - speechStartThreshold: 0.020               │    │  │
│  │   │      - silenceTimeout: 900ms                       │    │  │
│  │   │                                                      │    │  │
│  │   │   2. STT (Whisper)                               │    │  │
│  │   │      - Real-time transcription                    │    │  │
│  │   │      - Streaming mode                             │    │  │
│  │   │                                                      │    │  │
│  │   │   3. LLM (Ollama)                                 │    │  │
│  │   │      - Context from memory                        │    │  │
│  │   │      - Streaming response                         │    │  │
│  │   │      - Proactive interruptions                     │    │  │
│  │   │                                                      │    │  │
│  │   │   4. TTS (Kokoro)                                 │    │  │
│  │   │      - Real-time synthesis                        │    │  │
│  │   │      - Voice: user.voice_id                      │    │  │
│  │   │                                                      │    │  │
│  │   │   5. Echo Protection                             │    │  │
│  │   │      - 400ms tail guard (earpiece)               │    │  │
│  │   │      - 5s guard (speaker mode)                   │    │  │
│  │   │      - Text diff filter (no repeat)             │    │  │
│  │   │                                                      │    │  │
│  │   └──────────────────────────────────────────────────┘    │  │
│  └────────────────────────────────────────────────────────────┘  │
│      │                                                             │
│      │ SSE Audio Stream                                            │
│      ▼                                                             │
│  ┌────────────────────────────────────────────────────────────┐  │
│  │              Flutter VoiceCallScreen                        │  │
│  │   - AudioPlayer plays TTS response                        │  │
│  │   - Real-time mixing with mic input                        │  │
│  │   - Barge-in detection                                     │  │
│  └────────────────────────────────────────────────────────────┘  │
│      │                                                             │
│      ▼                                                             │
│  AI Speech Output                                                 │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

### Voice States (State Machine)

```
                    ┌─────────────┐
                    │    idle     │
                    └──────┬──────┘
                           │ startCall()
                           ▼
                    ┌─────────────┐
            ┌───────│ connecting  │──────┐
            │       └──────┬──────┘      │
            │              │               │ timeout/error
            │    connected │               │
            │              ▼               │
            │       ┌─────────────┐      │
            │       │  listening  │◄─────┘
            │       └──────┬──────┘
            │              │ userSpeech()
            │              ▼
            │       ┌─────────────┐
            │       │userSpeaking │
            │       └──────┬──────┘
            │              │ silenceDetected()
            │              ▼
            │       ┌─────────────┐
            │       │ processing  │
            │       └──────┬──────┘
            │              │ aiResponse()
            │              ▼
            │       ┌─────────────┐
            │       │  aiSpeaking │◄──────────┐
            │       └──────┬──────┘           │
            │              │                   │ userBargeIn()
            │    speechComplete()              │
            │              ▼                   │
            │       ┌─────────────┐           │
            └──────►│  listening  │───────────┘
                    └─────────────┘
                           │
                           │ endCall()
                           ▼
                    ┌─────────────┐
                    │   ended      │
                    └─────────────┘
```

### Barge-in Detection

```
AI is speaking
    │
    ▼
Continuous audio monitoring
    │
├── Energy > threshold (0.090 for speaker, 0.030 for earpiece)
│   │
│   └── Quiet window required (500ms speaker, 350ms earpiece)
│       │
│       └── If energy persists → INTERRUPT
│           │
│           ├── Stop TTS playback
│           ├── Flush LLM queue
│           ├── Send partial transcription
│           └── Start new user turn
│
└── Energy < threshold
    │
    └── Continue AI speech
```

### Echo Protection

```
AI speaks via TTS
    │
    ├── Route to earpiece (default)
    │   └── 400ms silence before mic re-enabled
    │
    └── Route to speaker (if user chooses)
        └── 5s silence + higher threshold
            └── Protects against speaker echo
```

### Current Issues (Identified)

| Issue | Severity | Description |
|-------|----------|-------------|
| Wake word integration | MEDIUM | Wake word service exists but full auth flow integration needs verification |
| Voice in chat vs dedicated call | LOW | Chat has dictation, dedicated screen has full-duplex - could be unified |

---

## 17. SECURITY ANALYSIS

### Implemented Security Features

| Feature | Status | Implementation |
|---------|--------|----------------|
| Password Hashing | ✅ FULL | PBKDF2-HMAC-SHA256 with salt |
| JWT Tokens | ✅ FULL | HS256, 7-day expiry |
| Refresh Tokens | ✅ FULL | 30-day expiry |
| Login Rate Limiting | ✅ FULL | 10 attempts per 5 minutes |
| OTP for Password Reset | ✅ FULL | 6-digit, 10-min TTL, hashed |
| Input Validation | ✅ FULL | Pydantic models, whitelist fields |
| Mass Assignment Protection | ✅ FULL | Only allowed fields updated |
| SQL Injection Prevention | ✅ FULL | SQLAlchemy ORM (parameterized) |
| CORS Configuration | ✅ FULL | Configured in main.py |
| Secure Storage | ✅ FULL | flutter_secure_storage for tokens |
| Environment Variables | ✅ FULL | Secrets not in code |
| Token Hash in Sessions | ✅ FULL | Never store raw tokens |

### Partially Implemented

| Feature | Status | Notes |
|---------|--------|-------|
| HTTPS | ⚠️ CONFIG | Requires reverse proxy (nginx/caddy) |
| Rate Limiting (General) | ⚠️ PARTIAL | Only login endpoint |
| Password Policy | ⚠️ PARTIAL | Min 8 chars only |
| Session Revocation | ⚠️ BASIC | Only on logout |

### Missing/Needs Review

| Feature | Status | Notes |
|---------|--------|-------|
| 2FA | ❌ MISSING | Could add TOTP |
| Account Lockout | ❌ MISSING | After failed attempts |
| API Key Rotation | ❌ MISSING | No mechanism |
| Audit Logging | ❌ MISSING | Who accessed what |
| Data Export (GDPR) | ❌ MISSING | User can request data |
| Data Deletion | ⚠️ BASIC | Cascade delete works |

### Secrets Management

```
Environment Variables (Backend):
├── ROSE_SECRET_KEY      ← JWT signing (REQUIRED)
├── ROSE_DATABASE_URL    ← DB connection
├── ROSE_SMTP_*         ← Email OTP
├── OLLAMA_API_KEY       ← Cloud LLM (optional)
├── GROQ_API_KEY        ← Backup LLM (optional)
└── OLLAMA_BASE_URL     ← Local Ollama

Secure Storage (Flutter):
├── auth_token
├── refresh_token
└── user preferences
```

---

## 18. PROJECT PROGRESS

### Estimated Completion: **85-90%**

#### Breakdown

| Component | Completion | Notes |
|-----------|------------|-------|
| Backend API | 95% | All endpoints implemented |
| Database Models | 100% | All tables defined |
| Frontend UI | 90% | All screens implemented |
| Voice System | 85% | Full-duplex works, wake word partial |
| AI Integration | 90% | All extractors working |
| Memory System | 90% | Semantic search functional |
| Module CRUD | 95% | All modules have full CRUD |
| Testing | 60% | Basic tests exist |
| Documentation | 70% | Inline comments, some gaps |
| Build/Release | 80% | Runs locally, release build TBD |

### Progress Evidence

**Fully Working:**
- User registration and login with JWT
- Chat with SSE streaming
- Voice calls with STT/TTS
- Task creation from conversation
- Memory storage and retrieval
- Expense tracking
- News feed
- All module screens render

**Working with Minor Issues:**
- Wake word detection (service works, full integration TBD)
- File uploads (backend works, some UI polish needed)

**Needs Testing:**
- Reminder notifications (scheduler configured, notification delivery unverified)
- Daily check-in calls (feature exists, end-to-end flow not tested)
- Medication reminders (notification delivery unverified)

---

## 19. COMPLETED VS REMAINING WORK

### Completed ✅

| Feature | Evidence |
|---------|----------|
| User Authentication | Login, register, OTP, JWT working |
| Chat Interface | SSE streaming, message history |
| Voice Calls | Full-duplex with Whisper/Kokoro |
| Task Management | CRUD + extraction from chat |
| Memory System | Semantic search with ChromaDB |
| Expense Tracker | CRUD + analytics |
| News Feed | Google News RSS integration |
| All 18 Modules | Screens exist for each |
| LLM Integration | HybridLLMClient routes properly |
| Web Search | DuckDuckGo grounding works |

### Remaining Work 🔧

| Item | Priority | Effort | Notes |
|------|----------|--------|-------|
| Wake Word Integration Testing | HIGH | 1-2 days | Service exists, needs full QA |
| Notification QA | HIGH | 1-2 days | Verify all reminder types |
| Daily Check-in Flow | MEDIUM | 2-3 days | End-to-end testing |
| Release Build | MEDIUM | 1 day | APK generation |
| Comprehensive Testing | MEDIUM | 3-5 days | Unit + integration tests |
| Documentation | LOW | 2-3 days | API docs, user guide |

### Known Bugs (Identified)

| Bug | Severity | Workaround |
|-----|----------|-------------|
| Wake word service error | MEDIUM | Using ListenMode.dictation instead of voiceRecognition |
| Chat screen scroll position | LOW | Reverse ListView handles auto-scroll |
| Reply message bug | FIXED | Was clearing before passing to sendTextMessage |

---

## 20. PROJECT STRENGTHS

1. **Comprehensive Module Coverage**
   - 18+ functional modules covering all personal assistant needs
   - Each module has both backend API and frontend UI

2. **Advanced AI Integration**
   - Hybrid LLM routing (cloud + local fallback)
   - Semantic memory with ChromaDB
   - Entity extraction from natural language
   - Web search grounding for factual queries

3. **Voice-First Architecture**
   - Full-duplex voice calls with real-time STT/TTS
   - Barge-in support for natural interruption
   - Echo protection mechanisms
   - Wake word detection

4. **Memory-Enabled Personalization**
   - Semantic search over user facts
   - Reinforcement learning (memory counts)
   - Forgetfulness pattern tracking

5. **Production-Ready Backend**
   - FastAPI with proper middleware
   - SQLAlchemy with async support
   - JWT authentication with refresh tokens
   - Rate limiting and security headers

6. **Modern Flutter Architecture**
   - Riverpod state management
   - GoRouter navigation
   - Glass morphism UI design
   - Responsive layouts

7. **Extraction Pipeline**
   - Automatic task/expense/medication creation from chat
   - Malayalam/English/Manglish support via LLM
   - Read-only queries never create records

8. **Multilingual Ready**
   - LLM handles multiple languages
   - Malayalam text extraction supported

---

## 21. PROJECT WEAKNESSES / RISKS

1. **External Service Dependencies**
   - Ollama must be running locally
   - Whisper model downloads on first use
   - Kokoro TTS requires setup

2. **No Containerization**
   - docker-compose not provided
   - Manual setup required for deployment

3. **Limited Testing**
   - Unit tests cover only auth and basic flows
   - No integration tests for voice pipeline
   - No E2E tests

4. **ChromaDB Optional**
   - Works without vector DB (SQLite fallback)
   - But semantic search quality reduced without it

5. **No Offline Mode**
   - AI requires Ollama (local or cloud)
   - Some features degrade without internet

6. **SMS/Voice Call Limitations**
   - Uses system dialer (tel: URI)
   - No actual phone call via app (safety constraint)

7. **Documentation Gaps**
   - No formal API documentation (/docs exists)
   - No user manual
   - Deployment guide incomplete

8. **Scalability**
   - SQLite by default (single-user design)
   - No connection pooling configuration
   - Single-process assumption for rate limiting

---

## 22. EXPECTED VIVA QUESTIONS

### Basic Project Questions

**Q: What is ROSE?**
A: ROSE (Reactive Omniscient Smart Experience) is an AI-powered personal assistant that combines voice interaction, natural language understanding, and memory management to help users manage tasks, expenses, health, and daily activities through conversational interfaces.

**Q: Why is it called ROSE?**
A: ROSE stands for Reactive Omniscient Smart Experience. The name also evokes "rose" as a personal assistant metaphor - always available, helpful, and smart.

**Q: What problem does it solve?**
A: It solves the problem of fragmented personal management by combining 18+ modules (tasks, expenses, medications, memory, etc.) into one unified AI assistant with voice capabilities, eliminating the need for multiple apps.

### Existing vs Proposed System

**Q: How is ROSE different from Siri/Google Assistant?**
A: Unlike generic assistants, ROSE has persistent memory of user preferences, tracks forgetfulness patterns, extracts structured data from conversation, and maintains deep integration with personal databases (tasks, expenses, medications) rather than just being a voice interface to web search.

**Q: Why not use existing apps like Todoist/Expensify?**
A: Those apps require manual data entry and don't have AI capabilities. ROSE automatically creates tasks and expenses from conversational text ("I need to buy milk tomorrow" creates a task), remembers user patterns, and provides voice interaction.

### Module Questions

**Q: How does the memory system work?**
A: Memories are stored in SQLite with text content and metadata. ChromaDB (optional) enables semantic search using embeddings. When a query is made, relevant memories are retrieved based on vector similarity and injected into the LLM's context. Memory reinforcement increments a counter when the same fact is mentioned again.

**Q: How are tasks created from chat?**
A: When a user sends a message, the `classify_intent()` function determines if it's a CREATE action. If so, `extract_task()` uses the LLM to extract structured data (title, deadline, priority) from natural language. The task is then saved to the database.

**Q: How does Hurry Mode work?**
A: When triggered, the `/api/modules/hurry` endpoint queries active tasks with upcoming deadlines, medications due, and unpaid bills. This context is sent to the LLM with a prompt to generate a short verbal checklist. The Flutter UI reads this aloud using TTS.

### Database Questions

**Q: Why use SQLite for a personal assistant?**
A: SQLite is ideal for single-user applications and development. The code supports PostgreSQL for production deployment via the ROSE_DATABASE_URL environment variable.

**Q: What is the relationship between Memory and SemanticMemoryIndex tables?**
A: Memory is the authoritative source (SQLite). SemanticMemoryIndex is a reference table that maps each memory to its ChromaDB vector ID. If ChromaDB is unavailable, the system falls back to SQL LIKE search.

**Q: How does the conversation-message relationship work?**
A: Each conversation can have many messages. The conversation_id foreign key links messages to their parent conversation. Messages have a role (user/assistant), content, and optional reply_to_id for threading.

### Technology Questions

**Q: Why use Ollama for local LLM?**
A: Ollama provides easy local LLM deployment without API costs. It supports various models (qwen, llama, mistral). The HybridLLMClient routes to cloud providers (Ollama Cloud, Groq) when configured for better quality.

**Q: What is the difference between Whisper and Kokoro?**
A: Whisper (OpenAI) converts speech to text (STT). Kokoro converts text to speech (TTS). Both run locally via the `openai-whisper` and `kokoro-onnx` packages.

**Q: Why both SQLite and ChromaDB?**
A: SQLite stores authoritative structured data (users, tasks, expenses). ChromaDB stores vector embeddings for semantic similarity search over memory. ChromaDB is optional - the system works with SQLite alone, just with reduced search quality.

### AI/ML Questions

**Q: How does intent classification work?**
A: The `classify_intent()` function sends the user message to the LLM with a structured prompt asking for JSON with intent (task/memory/expense/etc.), action (CREATE/READ/UPDATE/DELETE), and is_read_only flag. This determines which pipeline processes the message.

**Q: What is RAG and how does ROSE use it?**
A: RAG (Retrieval-Augmented Generation) is used when processing chat messages. Relevant memories are retrieved from the database (semantic or keyword search) and injected into the system prompt, giving the LLM context about the user's personal information before generating a response.

**Q: How does the extraction pipeline prevent hallucinations?**
A: The extraction functions use structured output prompts asking for JSON. Entity values must appear verbatim in the original text (grounding check). If extraction fails or returns invalid JSON, the system falls back to a safe default rather than hallucinating.

### Backend Questions

**Q: How does SSE streaming work in the chat endpoint?**
A: The `/api/chat/send` endpoint uses FastAPI's StreamingResponse with an async generator. As the LLM produces tokens, they're yielded as SSE-formatted data (`data: {"token": "..."}\n\n`). The Flutter client uses Dio with an SSE library to consume this stream and display tokens incrementally.

**Q: Why use APScheduler instead of Celery?**
A: APScheduler is simpler for single-process applications. It handles daily check-in scheduling, task reminders, and medication notifications within the same FastAPI process without requiring Redis or a separate worker.

### Frontend Questions

**Q: Why Riverpod over Bloc?**
A: Riverpod has better compile-time safety, easier dependency injection with providers, and simpler async handling. It also has better integration with GoRouter for navigation state.

**Q: How does the wake word wrapper work?**
A: `WakeWordWrapper` is a ConsumerStatefulWidget that wraps the entire app. It initializes `WakeWordService` which uses `speech_to_text` to continuously listen for the wake word phrase. When detected, it sets `callActiveProvider` to true and navigates to the voice call screen.

**Q: What is the glass morphism effect?**
A: Glass cards use `BackdropFilter` with blur (sigma 20) and a semi-transparent white/dark background. This creates the frosted glass appearance over the gradient background. Colors are adjusted based on light/dark theme.

### Security Questions

**Q: How are passwords secured?**
A: Passwords are hashed using PBKDF2-HMAC-SHA256 with a random 16-byte salt and 100,000 iterations. The format is `pbkdf2${salt_hex}${dk_hex}` stored in the database.

**Q: How does JWT authentication work?**
A: On login, the server returns an access token (7-day expiry) and refresh token (30-day expiry). The access token is sent in the Authorization header as Bearer token. FastAPI's `Depends(oauth2_scheme)` validates the token on protected endpoints.

**Q: Where should API keys be stored?**
A: Never in code. API keys should be in environment variables (`.env` file, loaded by the startup script). The Flutter app communicates only with the backend API, never directly with OpenAI/Ollama/etc.

### Architecture Questions

**Q: Why split between api/ and core/ directories?**
A: The `api/` directory contains route handlers (thin controllers). The `core/` directory contains business logic, AI processing, and integrations. This follows clean architecture principles with separation of concerns.

**Q: How do modules communicate?**
A: Modules are independent FastAPI routers. They communicate through the database (one module writes, another reads) and through the event bus (WebSocket notifications). There's no direct module-to-module API calls.

### Future Scope Questions

**Q: What could be improved?**
A: 1) Docker containerization for easy deployment
2) Multi-user support with organization accounts
3) End-to-end encryption for messages
4) Apple Watch / WearOS companion app
5) Integration with smart home devices
6) Collaborative features (shared lists)

**Q: How would you scale this for many users?**
A: 1) Switch from SQLite to PostgreSQL
2) Add Redis for session caching
3) Use Celery + RabbitMQ for background jobs
4) Deploy multiple FastAPI workers behind a load balancer
5) Use cloud vector DB (Pinecone) instead of ChromaDB

---

## 23. PROJECT INTRODUCTION SCRIPT

*For a 3-5 minute MCA presentation*

---

**Slide 1-2: Greeting & Title**

"Good morning/afternoon, respected panel members. I am [Your Name], and I am presenting my MCA project titled **ROSE - Reactive Omniscient Smart Experience: An AI-Powered Personal Assistant with Voice Interaction Capabilities**."

"This project was developed under the guidance of [Guide Name] from the Department of Computer Applications."

---

**Slide 3: Problem Statement**

"Modern users need to manage multiple aspects of their daily lives - tasks, expenses, medications, schedules - often using 10 or more separate applications. These apps are fragmented, require manual data entry, and lack personalization. There's no single assistant that remembers your preferences, understands your forgetfulness patterns, and can handle everything through voice."

---

**Slide 4: Existing System**

"Currently, users rely on separate applications for each function - Todoist for tasks, Walnut for expenses, Medisafe for medications, and so on. Voice assistants like Siri or Google Assistant lack persistent memory and can't extract structured data from conversation. Everything requires manual navigation and typing."

---

**Slide 5: Drawbacks**

"The existing approach has several limitations: first, **fragmentation** - users must switch between many apps. Second, **no personalization** - generic assistants don't remember you. Third, **manual entry only** - no automatic extraction from conversation. Fourth, **poor voice integration** - most features require typing. And fifth, **no forgetfulness tracking** - systems don't learn what you commonly forget."

---

**Slide 6: Proposed System**

"ROSE solves this by being a unified AI assistant that: understands natural language and extracts tasks, expenses, and other data automatically; remembers everything in semantic memory; speaks naturally through voice calls; proactively reminds you about medications and bills; and provides a voice-first experience where you can say 'I need to buy milk tomorrow' and a task is created automatically."

---

**Slide 7: Relevance**

"This project is practically relevant because it reduces daily cognitive load. It's technically relevant as it demonstrates RAG, semantic search, voice AI, and full-stack development. Socially, it helps elderly users and people with memory issues. And it's future-relevant as personal AI agents are the next frontier."

---

**Slide 8: Users**

"ROSE is designed for: everyday users who want one app for everything; busy professionals who need voice control; elderly users who benefit from medication reminders and simple interfaces; and users with memory issues who need a system that remembers for them."

---

**Slide 9: Modules**

"ROSE contains 18 functional modules including: Chat - conversational interface with AI; Voice Calls - real-time voice interaction; Tasks - full CRUD with automatic creation from chat; Memory - semantic search over personal facts; Expenses - tracking with analytics; Medications - dosage and reminder tracking; and many more including News, Shopping, Inventory, Calendar, Bills, Timeline, Reminders, and Hurry Mode for pre-departure checklists."

---

**Slide 10: Technologies**

"The technology stack includes: Flutter with Riverpod for the frontend; FastAPI with SQLAlchemy for the backend; SQLite for database with optional PostgreSQL; Ollama with qwen2.5:7b for local LLM; Whisper for speech-to-text; Kokoro for text-to-speech; ChromaDB for semantic memory; and Riverpod state management in Flutter."

---

**Slide 11-12: Architecture**

"The system follows a three-tier architecture. The Flutter app communicates via REST API and Server-Sent Events. The FastAPI backend handles routing to modules and AI processing. The AI pipeline uses hybrid LLM routing - preferring cloud providers like Ollama Cloud or Groq, with local Ollama as fallback. Memory retrieval augments prompts using RAG. All data persists in SQLite with ChromaDB for vector search."

---

**Slide 13: Current Status**

"The project is approximately 85-90% complete. All 18 modules are implemented with working CRUD operations. The voice call system with STT/TTS is functional. The AI extraction pipeline works for tasks, expenses, and memories. The main remaining work is thorough testing and some UI polish."

---

**Slide 14: Conclusion**

"In conclusion, ROSE demonstrates the integration of multiple AI technologies - LLM routing, semantic search, speech processing - into a practical personal assistant application. It shows how RAG, extraction, and voice interaction can work together to create a unified, personalized experience. Thank you. I'm now ready for your questions."

---

## 24. POWERPOINT STRUCTURE

| Slide | Title | Key Points | Diagram/Screenshot |
|--------|-------|------------|-------------------|
| 1 | Title | ROSE - Reactive Omniscient Smart Experience, Name, Register No, Guide, Institution | Project logo |
| 2 | Introduction | One-line description, Project type (MCA) | None |
| 3 | Problem Statement | Fragmented apps, manual entry, lack of personalization | Multiple app icons |
| 4 | Existing System | Current apps used, Siri/Google Assistant limitations | App screenshots |
| 5 | Drawbacks | Fragmentation, no memory, manual only, poor voice | Comparison table |
| 6 | Proposed System | Unified AI, voice-first, automatic extraction | ROSE app screenshot |
| 7 | Relevance | Practical, technical, social, future | None |
| 8 | Users | Target user types | User personas |
| 9 | Modules | List all 18 modules with icons | Module diagram |
| 10 | System Architecture | User → Frontend → API → Backend → AI/DB | Architecture diagram |
| 11 | Database Design | Key tables, relationships | ER diagram preview |
| 12 | Data Flow | Input → Processing → Output | DFD diagram |
| 13 | UI Design | Key screens | Screenshot grid |
| 14 | Technologies | Frontend, Backend, AI, Database | Technology icons |
| 15 | AI Pipeline | Intent → Extract → Memory → LLM → Response | Flowchart |
| 16 | Voice System | STT → LLM → TTS pipeline | Voice flow diagram |
| 17 | Security | JWT, hashing, encryption | Security features |
| 18 | Progress | 85-90% complete | Progress bar |
| 19 | Future Scope | Docker, multi-user, E2E encryption | Roadmap |
| 20 | Conclusion | Summary, key achievements | Thank you |

---

## 25. PRESENTATION REQUIREMENTS CHECKLIST

### Documents
- [ ] Project Scrum Book - NOT PROVIDED
- [ ] Project Worksheet signed by guide - NOT PROVIDED

### Introduction
- [x] Project Topic - ROSE defined
- [x] Existing System - Analyzed
- [x] Drawbacks - Documented
- [x] Proposed System - Explained
- [x] Relevance - Covered
- [x] Modules - All 18 listed
- [x] Users - Defined
- [x] Technologies - Identified

### Presentation
- [x] Module Description - Comprehensive
- [x] Database/Table Design - ER diagram ready
- [x] Form/UI Design - Screens identified
- [x] Class Diagram - In analysis
- [x] Use Case Diagram - In analysis
- [x] Other relevant diagrams - DFD, architecture ready

### Progress
- [x] Current status - 85-90% estimated
- [x] Completion percentage - Justified
- [x] Completed functionality - Listed
- [x] Remaining functionality - Identified

---

## 26. PRESENTATION RISK ANALYSIS

| Risk | Impact | Mitigation |
|------|--------|------------|
| Wake word not working demo | MEDIUM | Show chat dictation instead, note partial implementation |
| Voice call requires Ollama running | HIGH | Pre-start Ollama, have local fallback |
| News feed needs internet | MEDIUM | Test offline, show cached/demo data |
| Database needs initialization | HIGH | Pre-initialize SQLite, show existing data |
| Module screens not demoed | LOW | Show at least 3-4 key modules |
| PPT doesn't match code | MEDIUM | Verify all screenshots before presentation |
| Voice call latency | MEDIUM | Use short responses, pre-warm LLM |

---

## 27. FINAL REVIEW REPORT

### Project Title
**ROSE - Reactive Omniscient Smart Experience: An AI-Powered Personal Assistant with Voice Interaction Capabilities**

### Problem
Users manage daily life across 10+ separate applications with no personalization, manual data entry, and poor voice integration.

### Proposed Solution
A unified AI personal assistant with voice capabilities, semantic memory, and automatic data extraction from conversational text.

### Target Users
- Everyday users wanting unified task/expense management
- Busy professionals needing voice control
- Elderly users benefiting from medication reminders
- Users with memory issues

### Main Modules (18)
Chat, Voice Call, Tasks, Memory, Expenses, Medications, Bills, Timeline, Calendar, Inventory, Shopping, News, Reminders, Hurry Mode, Location, Auth, Settings, Onboarding

### Technology Stack
**Frontend:** Flutter, Riverpod, GoRouter, speech_to_text, flutter_tts
**Backend:** FastAPI, SQLAlchemy, APScheduler
**AI:** Ollama (local), HybridLLMClient (cloud routing), Whisper, Kokoro
**Database:** SQLite (dev), ChromaDB (vectors)

### Database
- 20+ tables including users, conversations, messages, tasks, memories, expenses, medications, bills, etc.
- One-to-many relationships with proper foreign keys
- 3NF normalized design

### AI/ML Components
- Hybrid LLM routing (cloud + local fallback)
- Intent classification for action routing
- Entity extraction (tasks, expenses, medications, memories)
- Semantic memory with ChromaDB
- RAG for contextual responses
- Whisper STT + Kokoro TTS for voice

### Architecture
Three-tier: Flutter App → FastAPI REST/SSE → Business Logic → AI Pipeline → SQLite/ChromaDB

### Current Status
**85-90% Complete**

### Major Completed Features
- Full authentication with JWT
- Chat with SSE streaming
- Voice calls with STT/TTS
- Task extraction from conversation
- Semantic memory search
- All 18 module UIs and APIs

### Major Remaining Work
- Wake word integration testing
- Notification delivery verification
- Comprehensive test suite
- Release build configuration

### Major Risks
- Demo requires Ollama running locally
- Voice call latency dependent on hardware
- Some modules need end-to-end testing

### Presentation Readiness

## 🟡 MOSTLY READY — MINOR PREPARATION REQUIRED

**Reason:** Core functionality is implemented and demonstrated. Main gaps are in testing documentation and some edge cases. With 1-2 days of preparation focusing on demo setup and testing the voice call flow, the project will be fully presentation-ready.

**Required before presentation:**
1. Ensure Ollama is running with qwen2.5:7b model
2. Test voice call flow end-to-end
3. Prepare demo script showing key features
4. Verify all module screens render correctly
5. Take current screenshots for PPT

**Strong Points:**
- Comprehensive module coverage (18 modules)
- Advanced AI integration (RAG, extraction, routing)
- Working voice system
- Production-ready backend patterns

**Areas Needing Attention:**
- Formal documentation
- Complete test suite
- Containerization/deployment guide

---

*Report generated for MCA Project Review*
*Project: ROSE - Reactive Omniscient Smart Experience*
*Developer: Roja Sebastian*

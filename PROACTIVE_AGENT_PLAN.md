# ROSE Proactive Agent Feature - Comprehensive Plan

## 1. Feature Overview

### 1.1 Concept Definition
**Proactive Agent** is a dynamic instruction-following system that allows users to define custom rules and actions using natural language, without hardcoding specific behaviors. When a user expresses an intent, ROSE interprets it, requests necessary permissions, sets up monitors/watchers, and executes actions proactively when conditions are met.

### 1.2 User Scenarios

#### Scenario 1: Email Monitoring & Proactive Call
```
User: "Watch all the emails I receive and call me when you receive an NBTL course email"
```

**AI Response Flow:**
1. Parse intent: Monitor emails, watch for "NBTL" keyword, call user on match
2. Check/request notification permission
3. Check/request email app notification access
4. Create email monitor rule
5. Confirm: "I'll monitor your emails and call you when an NBTL course email arrives"
6. When NBTL email received → Call user immediately

#### Scenario 2: Emergency Location Sharing
```
User: "Send my live location to my brother on WhatsApp with an emergency message"
```

**AI Response Flow:**
1. Parse intent: Get location, send via WhatsApp to specific contact with emergency message
2. Check/request location permission
3. Check/request contacts permission
4. Check/request WhatsApp access
5. Get live GPS coordinates
6. Compose WhatsApp message with location link
7. Send via WhatsApp deep link or direct share
8. Confirm: "Sent my location to your brother on WhatsApp"

#### Scenario 3: SMS Emergency Alert
```
User: "Send an emergency SMS to my wife"
```

**AI Response Flow:**
1. Parse intent: Send SMS with emergency message to contact
2. Check/request SMS permission
3. Check/request contacts permission
4. Compose emergency SMS
5. Send to wife's number
6. Confirm: "Emergency SMS sent to your wife"

#### Scenario 4: Direct Call with Message
```
User: "Call my brother and tell him I'm in an emergency"
```

**AI Response Flow:**
1. Parse intent: Make phone call to contact
2. Check/request phone permission
3. Check/request contacts permission
4. Dial brother's number
5. Optionally: Use TTS to deliver message during call

---

## 2. Architecture Design

### 2.1 System Components

```
┌─────────────────────────────────────────────────────────────────┐
│                        USER INPUT                                │
│              (Voice / Text / Proactive Trigger)                  │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                     INTENT PARSER                                │
│   ┌─────────────┐  ┌─────────────┐  ┌─────────────┐            │
│   │ Rule Parser │  │ Action      │  │ Condition   │            │
│   │             │  │ Extractor   │  │ Extractor   │            │
│   └─────────────┘  └─────────────┘  └─────────────┘            │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                   RULE ENGINE                                     │
│   ┌─────────────┐  ┌─────────────┐  ┌─────────────┐            │
│   │ Rule Store  │  │ Rule        │  │ Action      │            │
│   │ (SQLite)    │  │ Evaluator   │  │ Executor    │            │
│   └─────────────┘  └─────────────┘  └─────────────┘            │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                  PERMISSION MANAGER                               │
│   ┌─────────────┐  ┌─────────────┐  ┌─────────────┐            │
│   │ Permission  │  │ Runtime     │  │ Permission  │            │
│   │ Registry    │  │ Requester   │  │ Cache       │            │
│   └─────────────┘  └─────────────┘  └─────────────┘            │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                    SERVICE LAYER                                  │
│   ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐           │
│   │ Notifi-  │ │ Location│ │Contacts  │ │ Messaging│           │
│   │ cation   │ │ Service  │ │ Service  │ │ Service  │           │
│   │ Listener │ │          │ │          │ │ (SMS/    │           │
│   │          │ │          │ │          │ │ WhatsApp)│           │
│   └──────────┘ └──────────┘ └──────────┘ └──────────┘           │
│   ┌──────────┐ ┌──────────┐ ┌──────────┐                        │
│   │ Phone    │ │ Calendar │ │ App      │                        │
│   │ Service  │ │ Service  │ │ Monitor  │                        │
│   └──────────┘ └──────────┘ └──────────┘                        │
└─────────────────────────────────────────────────────────────────┘
```

### 2.2 Database Schema (SQLite)

```sql
-- User-defined rules table
CREATE TABLE proactive_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    rule_name TEXT,
    trigger_type TEXT NOT NULL, -- 'notification', 'location', 'time', 'voice_command'
    trigger_condition TEXT NOT NULL, -- JSON: {"app": "gmail", "keyword": "NBTL"}
    action_type TEXT NOT NULL, -- 'call', 'sms', 'whatsapp', 'notify', 'tts'
    action_params TEXT NOT NULL, -- JSON: {"contact": "brother", "message": "Emergency"}
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Permission tracking table
CREATE TABLE permission_registry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    permission_type TEXT NOT NULL, -- 'notification', 'location', 'contacts', 'sms', 'phone', 'whatsapp'
    granted_at TIMESTAMP,
    expires_at TIMESTAMP,
    is_active INTEGER DEFAULT 1
);

-- Action history/log
CREATE TABLE action_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_id INTEGER,
    user_id TEXT NOT NULL,
    action_type TEXT NOT NULL,
    action_result TEXT, -- 'success', 'failed', 'pending'
    execution_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    details TEXT, -- JSON with execution details
    FOREIGN KEY (rule_id) REFERENCES proactive_rules(id)
);
```

---

## 3. Detailed Implementation Plan

### 3.1 Phase 1: Backend Intent Parser & Rule Engine

#### 3.1.1 Intent Parser Module (`rose_extractor.py` additions)

```python
# New extraction patterns for proactive commands

PROACTIVE_PATTERNS = {
    'monitor_notification': [
        r'watch\s+(?:all\s+)?(?:my\s+)?(\w+)\s+(?:notifications?|emails?|messages?)',
        r'monitor\s+(\w+)\s+(?:notifications?|emails?|messages?)',
        r'alert\s+me\s+when\s+(?:an?\s+)?(\w+)\s+(?:email|notification|message)\s+arrives',
        r'tell\s+me\s+when\s+(?:i\s+)?(?:get|receive)\s+(?:an?\s+)?(\w+)',
    ],
    'proactive_call': [
        r'call\s+me\s+when\s+(?:an?\s+)?(\w+)',
        r'phone\s+me\s+when\s+(?:i\s+)?(?:get|receive)\s+(?:an?\s+)?(\w+)',
    ],
    'send_location': [
        r'send\s+(?:my\s+)?(?:live\s+)?location\s+to\s+(\w+)',
        r'share\s+(?:my\s+)?location\s+with\s+(\w+)',
        r'send\s+(?:my\s+)?location\s+to\s+my\s+(\w+)',
    ],
    'emergency_message': [
        r'emergency\s+(?:message|SMS)',
        r'urgent\s+(?:message|SMS)',
        r'help\s+message',
    ]
}
```

#### 3.1.2 Rule Engine Module (`rule_engine.py` - NEW FILE)

```python
# rose_backend/api/rule_engine.py

class RuleEngine:
    def __init__(self, db_path: str):
        self.db = sqlite3.connect(db_path)
        self._init_tables()

    def create_rule(self, user_id: str, trigger: dict, action: dict) -> int:
        """Create a new proactive rule"""
        cursor = self.db.cursor()
        cursor.execute('''
            INSERT INTO proactive_rules
            (user_id, trigger_type, trigger_condition, action_type, action_params)
            VALUES (?, ?, ?, ?, ?)
        ''', (
            user_id,
            trigger['type'],
            json.dumps(trigger['condition']),
            action['type'],
            json.dumps(action['params'])
        ))
        self.db.commit()
        return cursor.lastrowid

    def evaluate_rule(self, rule_id: int, context: dict) -> bool:
        """Evaluate if a rule's trigger condition is met"""
        rule = self.get_rule(rule_id)
        trigger_type = rule['trigger_type']
        condition = json.loads(rule['trigger_condition'])

        if trigger_type == 'notification':
            return self._evaluate_notification(condition, context)
        elif trigger_type == 'location':
            return self._evaluate_location(condition, context)
        return False

    def execute_action(self, rule_id: int) -> dict:
        """Execute the action for a rule"""
        rule = self.get_rule(rule_id)
        action_type = rule['action_type']
        params = json.loads(rule['action_params'])

        if action_type == 'call':
            return self._execute_call(params)
        elif action_type == 'whatsapp':
            return self._execute_whatsapp(params)
        elif action_type == 'sms':
            return self._execute_sms(params)
        elif action_type == 'notify':
            return self._execute_notification(params)
```

#### 3.1.3 API Endpoints

```
POST   /api/proactive/rules              - Create a new rule
GET    /api/proactive/rules              - List user's rules
GET    /api/proactive/rules/{id}         - Get specific rule
PUT    /api/proactive/rules/{id}         - Update rule
DELETE /api/proactive/rules/{id}         - Delete rule
POST   /api/proactive/rules/{id}/trigger - Manually trigger rule
GET    /api/proactive/permissions         - Get permission status
POST   /api/proactive/permissions/check  - Check/request permission
POST   /api/proactive/execute            - Execute action directly
```

### 3.2 Phase 2: Flutter Permission Manager

#### 3.2.1 Permission Types Enum

```dart
enum ProactivePermission {
  notificationListener,    // Read notifications from any app
  location,                // Access GPS location
  contacts,                // Read contacts
  phone,                   // Make calls
  sms,                     // Send SMS
  whatsapp,                // Access WhatsApp
  calendar,                // Read calendar events
  microphone,              // Already needed for voice
}
```

#### 3.2.2 Permission Manager Service

```dart
// rose_app/lib/core/services/permission_manager_service.dart

class PermissionManagerService {
  final Map<ProactivePermission, bool> _permissionCache = {};

  Future<bool> checkPermission(ProactivePermission permission);
  Future<bool> requestPermission(ProactivePermission permission);
  Future<void> openAppSettings();
  bool hasPermission(ProactivePermission permission);
  Future<PermissionStatus> getPermissionStatus(ProactivePermission permission);
}
```

#### 3.2.3 Permission Request Dialog

When AI needs a permission, it should:
1. Explain why the permission is needed
2. Show a native permission dialog if possible
3. Fall back to app settings if denied

### 3.3 Phase 3: Notification Listener Service

#### 3.3.1 Android NotificationListenerService

```xml
<!-- AndroidManifest.xml additions -->
<service
    android:name=".services.RoseNotificationListenerService"
    android:label="ROSE Notification Monitor"
    android:permission="android.permission.BIND_NOTIFICATION_LISTENER_SERVICE"
    android:exported="false">
    <intent-filter>
        <action android:name="android.service.notification.NotificationListenerService" />
    </intent-filter>
</service>
```

```kotlin
// RoseNotificationListenerService.kt

class RoseNotificationListenerService : NotificationListenerService() {
    private val ruleEngine = RuleEngine()

    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        sbn ?: return

        val packageName = sbn.packageName
        val extras = sbn.notification.extras
        val title = extras.getCharSequence(Notification.EXTRA_TITLE) ?: ""
        val text = extras.getCharSequence(Notification.EXTRA_TEXT) ?: ""

        // Check against active rules
        CoroutineScope(Dispatchers.IO).launch {
            val matchingRules = ruleEngine.getRulesForPackage(packageName)
            for (rule in matchingRules) {
                if (rule.matchesKeyword("$title $text")) {
                    ruleEngine.triggerRule(rule.id)
                }
            }
        }
    }
}
```

### 3.4 Phase 4: Location & Messaging Services

#### 3.4.1 Location Service

```dart
// rose_app/lib/core/services/proactive_location_service.dart

class ProactiveLocationService {
  Future<LocationData> getCurrentLocation();
  Stream<LocationData> getLocationStream();
  Future<String> generateLocationShareLink(double lat, double lng);
}
```

#### 3.4.2 WhatsApp Service

```dart
// rose_app/lib/core/services/proactive_messaging_service.dart

class ProactiveMessagingService {
  Future<void> sendWhatsAppMessage(String contactName, String message);
  Future<void> sendWhatsAppLocation(String contactName, double lat, double lng, String emergencyMessage);
  Future<void> sendSMS(String contactName, String message);
  Future<void> makePhoneCall(String contactName, {String? ttsMessage});
}
```

#### 3.4.3 WhatsApp Deep Link Format

```
https://wa.me/{phone_number}?text={url_encoded_message}
whatsapp://send?phone={phone_number}&text={url_encoded_message}
```

#### 3.4.4 Contact Resolver

```dart
class ContactResolver {
  Future<String?> resolvePhoneNumber(String contactName);
  Future<Map<String, dynamic>> getContactDetails(String contactName);
}
```

---

## 4. Implementation Files Structure

### 4.1 Backend Changes

```
rose_backend/
├── api/
│   ├── proactive.py          # NEW - Proactive API endpoints
│   └── rule_engine.py        # NEW - Rule engine logic
├── rose_extractor.py         # MODIFIED - Add proactive patterns
├── chat.py                   # MODIFIED - Integrate proactive commands
└── models/
    └── proactive.py          # NEW - Pydantic models
```

### 4.2 Flutter Changes

```
rose_app/
├── lib/
│   ├── core/
│   │   └── services/
│   │       ├── permission_manager_service.dart    # NEW
│   │       ├── proactive_location_service.dart   # NEW
│   │       ├── proactive_messaging_service.dart  # NEW
│   │       └── proactive_contact_service.dart     # NEW
│   ├── features/
│   │   └── proactive/
│   │       ├── screens/
│   │       │   ├── proactive_rules_screen.dart    # NEW - View/manage rules
│   │       │   └── proactive_settings_screen.dart # NEW
│   │       ├── providers/
│   │       │   ├── proactive_rules_provider.dart  # NEW
│   │       │   └── proactive_permissions_provider.dart # NEW
│   │       └── widgets/
│   │           ├── rule_card.dart                 # NEW
│   │           └── permission_tile.dart           # NEW
│   └── Android/
│       └── app/src/main/
│           └── java/.../
│               └── RoseNotificationListenerService.kt # NEW
```

---

## 5. User Command Processing Examples

### 5.1 Email Monitoring Flow

```
User: "Watch my emails and call me when I get an NBTL course email"

Backend Processing:
1. Intent Parser extracts:
   - trigger: {type: "notification", condition: {app: "gmail", keyword: "NBTL"}}
   - action: {type: "call", params: {tts: "You received an NBTL course email"}}

2. Response to user:
   "I'll need notification access to monitor your emails. May I have permission to read your notifications?"

3. After permission granted:
   - Create rule in database
   - Return: "Done! I'll call you whenever you receive an NBTL-related email."

4. When NBTL email arrives:
   - NotificationListener detects match
   - Triggers rule execution
   - AI initiates voice call
   - TTS: "You have received an email about NBTL course"
```

### 5.2 Location Sharing Flow

```
User: "Send my live location to my brother on WhatsApp with an emergency message"

Backend Processing:
1. Intent Parser extracts:
   - action: {
       type: "whatsapp_location",
       params: {
         contact: "brother",
         message: "Emergency! I'm in trouble. My location: {location_link}"
       }
     }

2. Response to user:
   "I need access to your location and contacts to do this. Is that okay?"

3. After permissions granted:
   - Get current GPS location
   - Resolve "brother" to phone number from contacts
   - Generate Google Maps link: https://maps.google.com/?q=lat,lng
   - Compose message with link
   - Open WhatsApp deep link to send

4. Return: "Sent my location to your brother on WhatsApp with your emergency message."
```

---

## 6. Permission Matrix

| Permission | Required For | How to Request | Fallback |
|------------|-------------|----------------|----------|
| Notification Listener | Email monitoring, app watches | Settings → ROSE → Notification access | Ask user to enable manually |
| Location | Location sharing, emergency | Standard location permission | Can't do location features |
| Contacts | Finding contacts by name | Standard contacts permission | Ask for phone number directly |
| Phone | Making calls | Standard phone permission | Can't make calls |
| SMS | Sending SMS | Standard SMS permission | Suggest WhatsApp instead |

---

## 7. Safety & Privacy Considerations

### 7.1 Security Measures
- All rules stored locally on device
- User must explicitly grant each permission type
- Rules can be deleted at any time
- Action logs maintained for transparency
- Location data never stored permanently

### 7.2 Privacy Safeguards
- AI explains what permission is needed before requesting
- User can revoke permissions anytime
- Notification content filtered by keyword rules only
- No third-party data sharing

### 7.3 Rate Limiting
- Maximum 10 active rules per user
- Action cooldown: 1 minute between same action type
- Notification monitoring debounce: 5 seconds

---

## 8. Testing Plan

### 8.1 Unit Tests
- Intent parser with various command phrasings
- Rule engine condition evaluation
- Permission status checking

### 8.2 Integration Tests
- Create rule → trigger notification → verify action
- Permission denied → graceful degradation
- Contact resolution accuracy

### 8.3 E2E Tests
- Full email monitoring scenario
- Emergency location sharing
- Multi-step proactive conversations

---

## 9. Implementation Order

### Phase 1 (Foundation)
1. Add intent parser patterns to `rose_extractor.py`
2. Create `rule_engine.py` backend module
3. Create proactive API endpoints
4. Add SQLite tables

### Phase 2 (Flutter Core)
5. Create `permission_manager_service.dart`
6. Create `proactive_location_service.dart`
7. Create `proactive_messaging_service.dart`
8. Create `proactive_contact_service.dart`

### Phase 3 (UI & Notification)
9. Implement `RoseNotificationListenerService` (Android)
10. Create proactive rules screen
11. Create permissions management screen
12. Integrate with chat screen for rule creation

### Phase 4 (Testing & Polish)
13. End-to-end testing
14. Error handling improvements
15. User feedback integration

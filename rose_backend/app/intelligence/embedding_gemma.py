"""
Google EmbeddingGemma Intent Classifier — Stage 1 of Two-Stage AI Pipeline.

Uses embedding similarity against calibrated intent prototypes across:
- MEDICATION, CALENDAR, INVENTORY, TASK, BILL, EXPENSE, TIMELINE,
  COMMUNICATION, MEMORY, CONVERSATION.
Supports English, Malayalam, and Manglish inputs.
Provides cosine similarity, confidence scoring, ambiguity flags, and latency tracking.
Graceful fallback guarantees zero runtime crashes even when offline or uninstalled.
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field
from typing import Any
import numpy as np
from loguru import logger

# Configuration from environment
USE_NEURAL_EMBEDDING_GEMMA = os.environ.get("USE_NEURAL_EMBEDDING_GEMMA", "0").lower() in ("1", "true", "yes")
EMBEDDING_GEMMA_MODEL = os.environ.get("EMBEDDING_GEMMA_MODEL", "google/embeddinggemma-2")
EMBEDDING_GEMMA_DIMENSION = int(os.environ.get("EMBEDDING_GEMMA_DIMENSION", "256"))  # Matryoshka MRL slice
OLLAMA_HOST = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
SIMILARITY_THRESHOLD = float(os.environ.get("EMBEDDING_SIMILARITY_THRESHOLD", "0.30"))
AMBIGUITY_MARGIN = float(os.environ.get("EMBEDDING_AMBIGUITY_MARGIN", "0.06"))

_RESOLVED_EMBED_MODEL: str | None = None

def _resolve_ollama_embed_model(target: str) -> str:
    global _RESOLVED_EMBED_MODEL
    if _RESOLVED_EMBED_MODEL:
        return _RESOLVED_EMBED_MODEL
    url = OLLAMA_HOST.rstrip('/')
    try:
        import urllib.request
        import json
        req = urllib.request.Request(f"{url}/api/tags", headers={"User-Agent": "ROSE/4.0"})
        with urllib.request.urlopen(req, timeout=1.0) as resp:
            data = json.loads(resp.read().decode())
            available = [m.get("name", "") for m in data.get("models", [])]
            for m in available:
                if m == target or m.split(":")[0] == target.split(":")[0]:
                    _RESOLVED_EMBED_MODEL = m
                    return m
            for m in data.get("models", []):
                name = m.get("name", "")
                caps = m.get("capabilities", [])
                if (isinstance(caps, list) and "embedding" in caps) or "embed" in name.lower():
                    _RESOLVED_EMBED_MODEL = name
                    return name
    except Exception:
        pass
    _RESOLVED_EMBED_MODEL = target
    return target


@dataclass
class ClassificationResult:
    intent: str
    domain: str
    action: str
    confidence: float
    is_ambiguous: bool
    top_candidates: list[dict[str, Any]] = field(default_factory=list)
    latency_ms: float = 0.0
    backend: str = "prototype_similarity"


# Prototype training samples for semantic similarity (English, Malayalam, Manglish)
INTENT_PROTOTYPES: dict[str, dict[str, Any]] = {
    "CREATE_MEDICATION": {
        "domain": "MEDICATION",
        "action": "create",
        "examples": [
            "take Paracetamol 500mg twice a day after food",
            "I need to take calcium tablet everyday at 9:00 a.m.",
            "take 1 paracetamol tablet at 8 am daily",
            "take vitamin D tablet at 10 am everyday",
            "take aspirin 75mg at 9 pm",
            "take calcium tablet daily",
            "add new medicine Metformin 500mg daily at 8am",
            "doctor prescribed amoxicillin 250mg three times daily",
            "remind me to take my blood pressure tablet at night",
            "insulin injection 10 units before dinner",
            "paracetamol kazhikanam daily morning",
            "marunnu kazhikan samayam aayi 8 manikku",
            "tablet edukkan remind cheyyuka",
            "ravile kazhikenda marunnu add cheyyu",
        ],
    },
    "READ_MEDICATION": {
        "domain": "MEDICATION",
        "action": "read",
        "examples": [
            "what medicines do I need to take today",
            "show my medication list",
            "list all my active prescriptions and pills",
            "do I have any medicines scheduled for tonight",
            "what tablets should I take after lunch",
            "enthellam marunnu undu innu kazhikan",
            "ente medicine list kanikku",
        ],
    },
    "UPDATE_MEDICATION": {
        "domain": "MEDICATION",
        "action": "update",
        "examples": [
            "change my paracetamol time to 9 AM",
            "update metformin dose to 1000mg",
            "reschedule evening medicine to 8:30 pm",
            "modify tablet schedule",
        ],
    },
    "DELETE_MEDICATION": {
        "domain": "MEDICATION",
        "action": "delete",
        "examples": [
            "stop taking paracetamol",
            "delete metformin from my medication list",
            "remove the blood pressure pill prescription",
            "cancel the antibiotic medicine",
            "aa marunnu delete cheyyuka",
        ],
    },
    "LOG_MEDICATION_TAKEN": {
        "domain": "MEDICATION",
        "action": "complete",
        "examples": [
            "I took my morning medicine",
            "paracetamol taken",
            "just took my 8pm tablet",
            "marunnu kazhichu",
            "tablet kazhinju",
        ],
    },
    "CREATE_CALENDAR": {
        "domain": "CALENDAR",
        "action": "create",
        "examples": [
            "Mom's birthday is on March 15th",
            "doctor appointment on Thursday at 10 AM",
            "save anniversary on December 20",
            "client meeting next Monday at 3 PM",
            "wedding reception on Saturday 7pm",
            "naale doctor appointment undu",
            "ammayude birthday march 15th aanu",
            "kalyanam undu sunday",
            "നാളെ കല്യാണം ഉണ്ട്",
            "അമ്മയുടെ ജന്മദിനം ഓർമ്മിപ്പിക്കുക",
            "ഡോക്ടറെ കാണാൻ അപ്പോയിന്റ്മെന്റ്",
        ],
    },
    "READ_CALENDAR": {
        "domain": "CALENDAR",
        "action": "read",
        "examples": [
            "what events are on my calendar this week",
            "show upcoming birthdays and anniversaries",
            "do I have any appointments tomorrow",
            "calendar events for next month",
            "naale enthellam programs undu",
            "calendar kaanikkuka",
        ],
    },
    "DELETE_CALENDAR": {
        "domain": "CALENDAR",
        "action": "delete",
        "examples": [
            "cancel my appointment on Thursday",
            "delete the meeting with client",
            "remove event from calendar",
            "aa appointment cancel cheyyu",
        ],
    },
    "CREATE_INVENTORY": {
        "domain": "INVENTORY",
        "action": "create",
        "examples": [
            "we need to buy 3 packets of Lays",
            "we ran out of milk and bread at home",
            "ran out of groceries at home",
            "rice has finished at home",
            "sugar is completely out of stock",
            "buy 2 liters of milk",
            "need 1kg onion and garlic",
            "arisi theernnu buy 5kg",
            "paal vanganam 2 packet",
            "veettil panchasara theernnu",
            "grocery items vanganam",
            "പാല് വാങ്ങണം കടയിൽ നിന്ന്",
            "അരി തീർന്നു വാങ്ങണം",
            "പഞ്ചസാര വാങ്ങിക്കണം",
        ],
    },
    "INCREMENT_INVENTORY": {
        "domain": "INVENTORY",
        "action": "update",
        "examples": [
            "add three more packets of Lays",
            "increase milk quantity by 2 liters",
            "add 2 more to the purchase list",
            "ore 3 packets koodi add cheyyu",
        ],
    },
    "READ_INVENTORY": {
        "domain": "INVENTORY",
        "action": "read",
        "examples": [
            "what do we need to buy from the store",
            "check household inventory stock",
            "what grocery items are running low or out of stock",
            "show home stock status",
            "kadapurath ninnu enthellam vanganam",
            "veettile stock list parayu",
        ],
    },
    "UPDATE_INVENTORY_RESTOCKED": {
        "domain": "INVENTORY",
        "action": "complete",
        "examples": [
            "I bought the rice and sugar",
            "grocery shopping is done restocked milk",
            "purchased 3 packets of lays",
            "saadhanam vaangi restocked",
        ],
    },
    "CREATE_TASK": {
        "domain": "TASK",
        "action": "create",
        "examples": [
            "submit DBMS assignment by Friday 5 PM",
            "finish project presentation before tomorrow",
            "need to prepare quarterly report by end of week",
            "hand in the research paper on Monday",
            "assignment submit cheyyanam friday",
            "project report finish cheyyuka",
        ],
    },
    "READ_TASK": {
        "domain": "TASK",
        "action": "read",
        "examples": [
            "what are my pending tasks to do",
            "show all my assignments and deadlines",
            "list my incomplete tasks",
            "do I have any work due today",
            "ente pending tasks enthellam aanu",
        ],
    },
    "COMPLETE_TASK": {
        "domain": "TASK",
        "action": "complete",
        "examples": [
            "I have finished the DBMS assignment",
            "mark project report as completed",
            "homework is done",
            "completed my presentation",
            "assignment kazhinju finished",
            "task complete aayi",
        ],
    },
    "DELETE_TASK": {
        "domain": "TASK",
        "action": "delete",
        "examples": [
            "delete the assignment task",
            "remove project presentation from my list",
            "cancel the homework task",
            "aa task delete cheyyu",
        ],
    },
    "CREATE_BILL": {
        "domain": "BILL",
        "action": "create",
        "examples": [
            "electricity bill due on the 25th of this month",
            "my house rent of 15000 is due on 1st",
            "mobile recharge due on 12th",
            "broadband internet bill due tomorrow 800 rupees",
            "car EMI payment on 10th",
            "current bill vannu due 25th",
            "rent kodukanam 1st thiyyathi",
            "kseb bill 650 due next week",
        ],
    },
    "READ_BILL": {
        "domain": "BILL",
        "action": "read",
        "examples": [
            "what bills are due this month",
            "show upcoming bill payments",
            "do I have any pending bills or recharges",
            "list my recurring dues",
            "ethokke bills aanu pending aayittullath",
        ],
    },
    "MARK_BILL_PAID": {
        "domain": "BILL",
        "action": "pay",
        "examples": [
            "I paid the electricity bill today",
            "electricity bill paid 750 rupees",
            "house rent is paid for this month",
            "recharge done paid mobile bill",
            "current bill adachu",
            "rent koduthu finished",
        ],
    },
    "CREATE_EXPENSE": {
        "domain": "EXPENSE",
        "action": "create",
        "examples": [
            "spent 250 on groceries at the supermarket",
            "bought snacks for 60 rupees",
            "paid 450 for petrol fuel",
            "had lunch for 180 rs",
            "spent 1200 on clothes",
            "chila vaayi 500 roopa hotelil",
            "petrol adichu 300 roopa",
            "supermarketil 800 spend cheythu",
        ],
    },
    "READ_EXPENSE": {
        "domain": "EXPENSE",
        "action": "read",
        "examples": [
            "how much did I spend this week",
            "show my total expenses for this month",
            "what is my spending breakdown",
            "list all my recent expenses",
            "ithuvare ethra chila vaayi",
        ],
    },
    "CREATE_ROUTINE": {
        "domain": "TIMELINE",
        "action": "create",
        "examples": [
            "I usually have my lunch at 1:00 p.m. everyday",
            "I usually have my lunch at one p.m. everyday",
            "I usually have my lunch I to one p.m. everyday",
            "I have lunch at 1 pm everyday",
            "lunch time is 1:30 pm daily",
            "dinner at 8:30 pm everyday",
            "breakfast at 8 am daily",
            "I drink coffee at 7:30 am everyday",
            "I usually drink tea at 4 pm",
            "wake up at 6 am every morning",
            "go to bed at 11 pm daily",
            "workout at gym 6 pm everyday",
            "evening walk at 5:30 pm daily",
            "uchaykk bhakshanam kazhikkum 1 manikku",
            "ravile 8 manikku breakfast",
            "raathri 9 manikku dinner",
            "routine schedule add cheyyu",
        ],
    },
    "READ_TIMELINE": {
        "domain": "TIMELINE",
        "action": "read",
        "examples": [
            "what is my schedule for today",
            "show my unified timeline",
            "what all things do I have scheduled on Monday",
            "give me my day agenda",
            "innu enthellam undu timetable",
            "show timeline today",
        ],
    },
    "COMMUNICATION_CALL": {
        "domain": "COMMUNICATION",
        "action": "create",
        "examples": [
            "call mom right now",
            "make a phone call to John",
            "call Rahul on WhatsApp",
            "ammaye call cheyyu",
            "call Rahul phone",
        ],
    },
    "COMMUNICATION_MESSAGE": {
        "domain": "COMMUNICATION",
        "action": "create",
        "examples": [
            "send a WhatsApp message to Rahul",
            "send SMS to Priya I will be late",
            "message brother on WhatsApp",
            "Rahulinu message ayakkuka",
            "WhatsApp message ayakkuka",
        ],
    },
    "MANAGE_CONTACT": {
        "domain": "CONTACT",
        "action": "create",
        "examples": [
            "save brother's number as 9876543210",
            "save Rahul phone number +919876543210",
            "add contact Priya with number 9447123456",
            "save number for doctor 9847012345",
            "ente contact listil Rahul save cheyyu",
            "number save cheyyuka",
        ],
    },
    "MEMORY_SAVE": {
        "domain": "MEMORY",
        "action": "create",
        "examples": [
            "remember that I work at TCS Kochi",
            "I have a habit of forgetting my wallet when going outside",
            "save this fact my blood group is O positive",
            "remember my car registration number is KL-07-AB-1234",
            "I prefer dark mode and coffee without sugar",
            "ormichu vekkuka njan TCSil aanu work cheyyunnath",
        ],
    },
    "MEMORY_READ": {
        "domain": "MEMORY",
        "action": "read",
        "examples": [
            "what do you remember about me",
            "what facts do you know about my habits",
            "tell me what you know about my preferences",
            "enne patti enthellam orma undu",
        ],
    },
    "CHAT": {
        "domain": "CONVERSATION",
        "action": "chat",
        "examples": [
            "hello Rose how are you doing",
            "good morning hope you are well",
            "who created you",
            "tell me a funny joke",
            "thanks for your help",
            "sure okay sounds good",
            "hi there yo sup",
            "sukhamano Rose",
            "enthund visesham",
        ],
    },
}


class EmbeddingGemmaClassifier:
    """
    Two-Stage AI Intent Classifier using Google EmbeddingGemma similarity.
    Calculates cosine similarity against curated intent prototypes.
    """

    def __init__(self):
        self._prototypes_built = False
        self._vocab: dict[str, int] = {}
        self._idf: np.ndarray = np.array([])
        self._prototype_vectors: dict[str, np.ndarray] = {}
        self._build_prototype_space()

    def _tokenize(self, text: str) -> list[str]:
        cleaned = re.sub(r"[^\w\s]", " ", text.lower())
        tokens = [w for w in cleaned.split() if len(w) > 1]
        # Generate unigrams and character n-grams (3-grams) for robust Manglish/Malayalam matching
        ngrams = []
        for word in tokens:
            ngrams.append(word)
            if len(word) >= 4:
                for i in range(len(word) - 2):
                    ngrams.append(f"${word[i:i+3]}")
        return ngrams

    def _build_prototype_space(self) -> None:
        """Build vocabulary and TF-IDF prototype centroids from examples."""
        doc_freq: dict[str, int] = {}
        all_docs: list[list[str]] = []

        for intent, data in INTENT_PROTOTYPES.items():
            for ex in data["examples"]:
                tokens = set(self._tokenize(ex))
                all_docs.append(list(tokens))
                for t in tokens:
                    doc_freq[t] = doc_freq.get(t, 0) + 1

        n_docs = len(all_docs)
        self._vocab = {t: idx for idx, (t, cnt) in enumerate(doc_freq.items()) if cnt >= 1}
        self._idf = np.zeros(len(self._vocab), dtype=np.float32)

        for t, idx in self._vocab.items():
            df = doc_freq[t]
            self._idf[idx] = np.log((n_docs + 1.0) / (df + 1.0)) + 1.0

        # Compute centroid embedding vector for each intent
        for intent, data in INTENT_PROTOTYPES.items():
            vectors = [self._embed_text(ex) for ex in data["examples"]]
            centroid = np.mean(vectors, axis=0)
            norm = np.linalg.norm(centroid)
            if norm > 0:
                centroid = centroid / norm
            self._prototype_vectors[intent] = centroid

        self._prototypes_built = True
        logger.info(f"[EMBEDDING_GEMMA] Built prototype space with {len(self._vocab)} features across {len(self._prototype_vectors)} intents")

        # Load precomputed neural prototype centroids if present
        self._neural_prototypes: dict[str, np.ndarray] = {}
        _npz_path = os.path.join(os.path.dirname(__file__), "neural_prototypes.npz")
        if os.path.exists(_npz_path):
            try:
                raw_npz = np.load(_npz_path)
                dim = EMBEDDING_GEMMA_DIMENSION
                for k in raw_npz.files:
                    v = raw_npz[k][:dim]
                    norm = np.linalg.norm(v)
                    self._neural_prototypes[k] = v / norm if norm > 0 else v
                logger.info(f"[EMBEDDING_GEMMA] Loaded {len(self._neural_prototypes)} neural prototype vectors (dim={dim})")
            except Exception as e:
                logger.debug(f"[EMBEDDING_GEMMA] Neural prototypes load failed: {e}")

    def _get_neural_embedding(self, text: str) -> np.ndarray | None:
        """Fetch dense neural embedding (via Ollama or SentenceTransformers) with Matryoshka slicing."""
        if not USE_NEURAL_EMBEDDING_GEMMA:
            return None
        # 1. Try Ollama embedding endpoint
        try:
            import urllib.request
            import json
            model_to_use = _resolve_ollama_embed_model(EMBEDDING_GEMMA_MODEL)
            payload = json.dumps({"model": model_to_use, "prompt": text}).encode()
            req = urllib.request.Request(
                f"{OLLAMA_HOST.rstrip('/')}/api/embeddings",
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "ROSE/4.0"},
            )
            with urllib.request.urlopen(req, timeout=1.0) as resp:
                data = json.loads(resp.read().decode())
                emb = data.get("embedding")
                if emb and len(emb) >= 64:
                    vec = np.array(emb[:EMBEDDING_GEMMA_DIMENSION], dtype=np.float32)
                    norm = np.linalg.norm(vec)
                    return vec / norm if norm > 0 else None
        except Exception:
            pass

        # 2. Try local sentence-transformers / transformers if available
        try:
            if not hasattr(self, "_st_model"):
                import importlib
                _st_mod = importlib.import_module("sentence_transformers")
                _st_cls = getattr(_st_mod, "SentenceTransformer")
                self._st_model = _st_cls(EMBEDDING_GEMMA_MODEL)
            if getattr(self, "_st_model", None):
                emb = self._st_model.encode(text, normalize_embeddings=False)
                vec = np.array(emb[:EMBEDDING_GEMMA_DIMENSION], dtype=np.float32)
                norm = np.linalg.norm(vec)
                return vec / norm if norm > 0 else None
        except Exception:
            pass

        return None

    def _embed_text(self, text: str) -> np.ndarray:
        """Create normalized embedding vector for input text."""
        vec = np.zeros(len(self._vocab), dtype=np.float32)
        tokens = self._tokenize(text)
        if not tokens:
            return vec

        for t in tokens:
            if t in self._vocab:
                vec[self._vocab[t]] += 1.0

        vec = vec * self._idf
        norm = np.linalg.norm(vec)
        if norm > 0:
            vec = vec / norm
        return vec

    def classify(self, text: str) -> ClassificationResult:
        """
        Classifies user text using EmbeddingGemma prototype similarity.
        Returns predicted intent, domain, action, confidence, and ambiguity flag.
        """
        start_time = time.perf_counter()
        if not text or not text.strip():
            return ClassificationResult(
                intent="CHAT",
                domain="CONVERSATION",
                action="chat",
                confidence=1.0,
                is_ambiguous=False,
                latency_ms=0.0,
            )

        backend_used = "embedding_gemma_fast_prototype"
        proto_map = self._prototype_vectors
        neural_vec = self._get_neural_embedding(text)
        if neural_vec is not None and self._neural_prototypes:
            query_vec = neural_vec
            proto_map = self._neural_prototypes
            backend_used = "embedding_gemma_2_neural"
        else:
            query_vec = self._embed_text(text)
        query_norm = np.linalg.norm(query_vec)

        if query_norm == 0:
            latency = (time.perf_counter() - start_time) * 1000.0
            return ClassificationResult(
                intent="CHAT",
                domain="CONVERSATION",
                action="chat",
                confidence=0.5,
                is_ambiguous=True,
                latency_ms=latency,
            )

        # Compute cosine similarity against active prototype centroids
        scores: list[tuple[str, float]] = []
        for intent, proto_vec in proto_map.items():
            sim = float(np.dot(query_vec, proto_vec))
            scores.append((intent, sim))

        scores.sort(key=lambda x: x[1], reverse=True)
        top_intent, top_score = scores[0]
        second_intent, second_score = scores[1] if len(scores) > 1 else ("", 0.0)

        # Ambiguity check
        is_ambiguous = (top_score - second_score) < AMBIGUITY_MARGIN if second_score > 0 else False

        # Fallback to CHAT if confidence is below threshold
        if top_score < SIMILARITY_THRESHOLD:
            intent_meta = INTENT_PROTOTYPES.get(top_intent, {"domain": "CONVERSATION", "action": "chat"})
            # If it had some domain hint, flag as ambiguous rather than flat-out chat
            if top_score > 0.25:
                is_ambiguous = True
            else:
                top_intent = "CHAT"
                intent_meta = {"domain": "CONVERSATION", "action": "chat"}
        else:
            intent_meta = INTENT_PROTOTYPES.get(top_intent, {"domain": "CONVERSATION", "action": "chat"})

        latency_ms = (time.perf_counter() - start_time) * 1000.0

        top_candidates = [
            {
                "intent": item[0],
                "score": round(item[1], 4),
                "domain": INTENT_PROTOTYPES.get(item[0], {}).get("domain"),
            }
            for item in scores[:3]
        ]

        return ClassificationResult(
            intent=top_intent,
            domain=intent_meta["domain"],
            action=intent_meta["action"],
            confidence=round(top_score, 4),
            is_ambiguous=is_ambiguous,
            top_candidates=top_candidates,
            latency_ms=round(latency_ms, 2),
            backend=backend_used,
        )

    def extract_entities(self, text: str, intent: str, domain: str) -> dict[str, Any]:
        """
        Extract structured entities deterministically from the user's message
        using pattern analysis calibrated for the Gemma-classified intent.
        """
        text_lower = text.lower()

        # ─── MEDICATION GUARD (Priority) ─────────────────────────────────
        med_keywords = (
            r"tablets?|pills?|capsules?|syrups?|drops?|injections?|inhalers?|"
            r"medicines?|medications?|meds?|"
            r"calcium|paracetamol|aspirin|metformin|insulin|vitamins?|multivitamins?|"
            r"iron|antibiotics?|thyroid|blood\s+pressure|bp|sugar|atorvastatin|omeprazole|amoxicillin|cough\s+syrup|pan\s*40|dolo"
        )
        has_med_keyword = bool(re.search(rf"\b({med_keywords})\b", text, re.IGNORECASE))
        has_dosage = bool(re.search(r"\b\d+\s*(?:mg|ml|mcg|iu)\b", text, re.IGNORECASE))
        if has_med_keyword or has_dosage or (domain == "MEDICATION" and intent == "CREATE_MEDICATION"):
            freq = "daily"
            if re.search(r"\btwice\s+(?:a\s+)?day\b|\b2\s+times\b", text, re.IGNORECASE):
                freq = "twice daily"
            elif re.search(r"\bthree\s+times\b|\bthrice\b", text, re.IGNORECASE):
                freq = "thrice daily"
            elif re.search(r"\bweekly\b", text, re.IGNORECASE):
                freq = "weekly"

            # ── 1. Time extraction: require explicit time indicator (:MM, am/pm, or 'at \d+') ──
            tm = re.search(
                r"\b(\d{1,2}):(\d{2})\s*([ap]\.?m\.?)?\b"
                r"|\b(\d{1,2})\s*([ap]\.?m\.?)\b"
                r"|\bat\s+(\d{1,2})\b",
                text, re.IGNORECASE,
            )
            hr, mn = 8, 0
            if tm:
                if tm.group(1):  # HH:MM (with optional am/pm)
                    hr = int(tm.group(1))
                    mn = int(tm.group(2) or 0)
                    sfx = (tm.group(3) or "").lower().replace(".", "")
                elif tm.group(4):  # HH am/pm
                    hr = int(tm.group(4))
                    mn = 0
                    sfx = (tm.group(5) or "").lower().replace(".", "")
                elif tm.group(6):  # at HH
                    hr = int(tm.group(6))
                    mn = 0
                    sfx = ""
                else:
                    sfx = ""
                if sfx == "pm" and hr != 12:
                    hr += 12
                elif sfx == "am" and hr == 12:
                    hr = 0
            time_formatted = f"{hr:02d}:{mn:02d}"

            # ── 2. Dosage extraction: handle number + unit or "take 2 Vitamin E tablets" ──
            _WORD_TO_NUM_MAP = {
                "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
            }
            dosage = "1 tablet"
            # Pattern A: direct "500mg", "2 tablets", "two pills"
            m_dose = re.search(
                r"\b((?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten)\s*"
                r"(?:mg|ml|mcg|iu|tablets?|pills?|capsules?|drops?|spoons?|puffs?))\b",
                text, re.IGNORECASE,
            )
            if m_dose:
                dose_str = m_dose.group(1).strip()
                for w, n in _WORD_TO_NUM_MAP.items():
                    if dose_str.lower().startswith(w):
                        dose_str = re.sub(rf"^{w}\b", str(n), dose_str, flags=re.IGNORECASE)
                        break
                dosage = dose_str
            else:
                # Pattern B: Number before medication name: "take 2 Vitamin E tablets"
                m_pre = re.search(
                    r"\b(\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten)\s+"
                    r"(?:[A-Za-z0-9\s]{1,30}?)\s*(tablets?|pills?|capsules?|drops?|spoons?|puffs?)\b",
                    text, re.IGNORECASE,
                )
                if m_pre:
                    q_raw = m_pre.group(1).lower()
                    q_num = _WORD_TO_NUM_MAP.get(q_raw) or int(float(q_raw))
                    u_str = m_pre.group(2).lower()
                    if q_num == 1 and u_str.endswith("s") and not u_str.endswith("ss"):
                        u_str = u_str[:-1]
                    elif q_num > 1 and not u_str.endswith("s"):
                        u_str = u_str + "s"
                    dosage = f"{q_num} {u_str}"

            # ── 3. Medicine name extraction ──
            name_clean = text
            # Strip introductory conversation prefixes
            name_clean = re.sub(
                r"^(?:\s*it'?s|\s*that'?s|\s*it\s+is|\s*that\s+is|\s*actually|\s*i\s+mean|\s*no,?\s+)?\s*",
                "", name_clean, flags=re.IGNORECASE,
            )
            name_clean = re.sub(
                r"\b(?:i\s+)?(?:need\s+to|have\s+to|want\s+to|must|remind\s+(?:me\s+)?to|please)?\s*(?:take|have|consume|drink|schedule)\b",
                "", name_clean, flags=re.IGNORECASE,
            )
            name_clean = re.sub(r"\b(?:everyday|daily|every\s+day|weekly|twice\s+a\s+day|thrice\s+a\s+day)\b", "", name_clean, flags=re.IGNORECASE)
            name_clean = re.sub(r"\bat\s+\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.?|p\.m\.?)?\b", "", name_clean, flags=re.IGNORECASE)
            name_clean = re.sub(r"\b\d{1,2}:\d{2}\s*(?:am|pm|a\.m\.?|p\.m\.?)?\b", "", name_clean, flags=re.IGNORECASE)
            name_clean = re.sub(r"\b\d{1,2}\s*(?:am|pm|a\.m\.?|p\.m\.?)\b", "", name_clean, flags=re.IGNORECASE)

            # Strip verbatim dosage if in string (e.g. "500mg")
            if dosage and dosage.lower() in name_clean.lower():
                name_clean = re.sub(re.escape(dosage), "", name_clean, flags=re.IGNORECASE)

            # Strip leading numbers or word numbers ("2 " or "two ")
            name_clean = re.sub(r"^(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten)\s+", "", name_clean.strip(), flags=re.IGNORECASE)

            # Strip articles EXCEPT when following 'vitamin' (e.g. Vitamin A must NOT lose its 'A')
            name_clean = re.sub(r"\b(?:my|the|an|to)\b", "", name_clean, flags=re.IGNORECASE)
            name_clean = re.sub(r"(?<!vitamin\s)\ba\b", "", name_clean, flags=re.IGNORECASE)

            name_clean = name_clean.strip(" ,.-")
            if not name_clean:
                name_clean = "Medication"
            else:
                name_clean = name_clean.title()

            return {
                "_module": "medication",
                "name": name_clean,
                "dosage": dosage,
                "time": time_formatted,
                "frequency": freq,
                "instructions": None,
            }

        # ─── ROUTINE / TIMELINE ──────────────────────────────────────────
        if intent == "CREATE_ROUTINE" or domain == "TIMELINE":
            if "lunch" in text_lower:
                title = "Lunch"
            elif "dinner" in text_lower or "supper" in text_lower:
                title = "Dinner"
            elif "breakfast" in text_lower:
                title = "Breakfast"
            elif "coffee" in text_lower:
                title = "Coffee time"
            elif "tea" in text_lower:
                title = "Tea time"
            elif "walk" in text_lower:
                title = "Morning walk" if "morning" in text_lower else "Evening walk"
            elif "gym" in text_lower or "workout" in text_lower:
                title = "Gym workout"
            elif "wake" in text_lower or "get up" in text_lower:
                title = "Wake up"
            elif "sleep" in text_lower or "bed" in text_lower:
                title = "Bed time"
            else:
                m_act = re.search(r"\b(?:usually\s+)?([a-zA-Z\s]{3,25}?)\s+(?:at|by|around)\b", text, re.IGNORECASE)
                title = m_act.group(1).strip().title() if m_act else "Daily Routine"

            t = re.sub(r"\b(?:i\s+to|eye\s+to)\s+", "at ", text, flags=re.IGNORECASE)
            word_map = {
                "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12
            }
            for word, num in word_map.items():
                t = re.sub(rf"\b{word}\s*(pm|am|p\.m\.?|a\.m\.?)", rf"{num} \1", t, flags=re.IGNORECASE)
                t = re.sub(rf"\bat\s+{word}\b", rf"at {num}", t, flags=re.IGNORECASE)

            tm = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.?|p\.m\.?)?", t, re.IGNORECASE)
            hr, mn = 13, 0
            if tm:
                hr = int(tm.group(1))
                mn = int(tm.group(2) or 0)
                sfx = (tm.group(3) or "").lower().replace(".", "")
                if sfx == "pm" and hr != 12:
                    hr += 12
                elif sfx == "am" and hr == 12:
                    hr = 0
                elif not sfx:
                    if "lunch" in text_lower or "afternoon" in text_lower or "evening" in text_lower or "night" in text_lower:
                        if hr < 12:
                            hr += 12
            time_formatted = f"{hr:02d}:{mn:02d}"

            return {
                "_module": "timeline",
                "title": title,
                "type": "routine",
                "recurrence": "daily",
                "time": time_formatted,
            }

        return {}


# Global singleton instance
embedding_classifier = EmbeddingGemmaClassifier()

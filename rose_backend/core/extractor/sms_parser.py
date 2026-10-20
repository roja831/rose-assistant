"""
ROSE SMS Parser — Bank transaction SMS extractor.

Extracts structured expense data from bank debit/credit SMS notifications.
No API key required — uses regex for common Indian bank patterns first,
falls back to LLM (Ollama/Groq) for unrecognized formats.

Supports: HDFC, SBI, ICICI, Axis, Kotak, YES Bank, PNB, BOI, Canara, IndusInd,
          Federal, RBL, Airtel Payments, Paytm, PhonePe, NPCI UPI SMS.
"""
import re
import json
from typing import Optional
from loguru import logger

# ─── Regex patterns ───────────────────────────────────────────────────────────

_AMOUNT_PATTERN = re.compile(
    r'(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d{1,2})?)',
    re.IGNORECASE
)

_DEBIT_KEYWORDS = re.compile(
    r'\b(?:debited|debit|spent|paid|withdrawn|purchase|charged|payment(?:\s+of)?|'
    r'transferred|sent|debited from|deducted|used at|txn at)\b',
    re.IGNORECASE
)

_CREDIT_KEYWORDS = re.compile(
    r'\b(?:credited|credit|received|deposited|refund(?:ed)?|reversed|cashback|added)\b',
    re.IGNORECASE
)

_BALANCE_PATTERN = re.compile(
    r'(?:avl\.?\s*bal(?:ance)?|balance|bal|available\s+balance)\s*(?:is|:)?\s*(?:rs\.?|inr|₹)?\s*([\d,]+(?:\.\d{1,2})?)',
    re.IGNORECASE
)

_MERCHANT_PATTERN = re.compile(
    r'(?:at|to|for|from|via|merchant:?|pos:?|info:?|towards)\s+([A-Za-z0-9\s&\-\.\']+?)(?:\s+on\s|\s+ref|\s+txn|\.|$)',
    re.IGNORECASE
)

_ACCOUNT_PATTERN = re.compile(
    r'(?:a/c|acct?\.?|card|xxxx|xx|x{2,})\s*(?:no\.?)?\s*[xX*]*(\d{4})',
    re.IGNORECASE
)

_UPI_REF_PATTERN = re.compile(
    r'(?:upi\s*ref\.?(?:\s*no\.?)?|ref\.?\s*no\.?|transaction\s*id)\s*:?\s*(\d{8,})',
    re.IGNORECASE
)

_DATE_PATTERN = re.compile(
    r'(\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{2,4})',
    re.IGNORECASE
)

# ─── Known app aliases that deliver bank/transaction notifications ────────────

SMS_APP_ALIASES = {'sms', 'gmail', 'outlook', 'messages'}

BANK_SENDER_IDS = {
    'hdfcbk', 'hdfc', 'hdfcbank', 'sbi', 'sbicrd', 'sbiinb', 'sbipsg',
    'icicib', 'icici', 'icicin', 'axisbk', 'axisnf', 'axisbank',
    'kotak', 'kotakb', 'yesbank', 'yesbk', 'pnb', 'punbk', 'boi',
    'cnrbnk', 'canara', 'indbnk', 'indusind', 'fedbk', 'federal',
    'rblbnk', 'paytm', 'phonepe', 'googpe', 'gpay', 'airpay',
    'txnalrt', 'alrtbnk', 'bankalrt',
}


def is_bank_sms(title: str, text: str, sender: str = '') -> bool:
    """Return True if this notification looks like a bank transaction SMS."""
    sender_lower = sender.lower().strip()
    for bank_id in BANK_SENDER_IDS:
        if bank_id in sender_lower:
            return True

    combined = f'{title} {text}'.lower()
    if not _AMOUNT_PATTERN.search(combined):
        return False
    if not (_DEBIT_KEYWORDS.search(combined) or _CREDIT_KEYWORDS.search(combined)):
        return False

    bank_keywords = re.compile(
        r'\b(?:a/c|acct|account|card|upi|neft|imps|rtgs|txn|transaction|balance|bal|avl|'
        r'ref no|reference|xxxx|hdfc|sbi|icici|axis|kotak|paytm|phonepe)\b',
        re.IGNORECASE
    )
    return bool(bank_keywords.search(combined))


def _categorise_merchant(merchant: Optional[str], full_text: str) -> str:
    text = ((merchant or '') + ' ' + full_text).lower()
    categories = [
        ('Food & Dining', r'zomato|swiggy|uber\s*eat|food|restaurant|cafe|pizza|hotel|biryani|dhaba|canteen'),
        ('Shopping', r'amazon|flipkart|myntra|ajio|meesho|nykaa|bigbasket|dmart|reliance|store|mart|shop|mall'),
        ('Transport', r'uber|ola|rapido|irctc|railway|metro|bus|cab|taxi|fuel|petrol|diesel|parking'),
        ('Healthcare', r'hospital|pharmacy|medical|clinic|doctor|apollo|fortis|lab|test|medicine|chemist'),
        ('Utilities', r'electricity|water|gas|broadband|internet|airtel|jio|bsnl|vodafone|vi\b|tata\s*power'),
        ('Entertainment', r'netflix|amazon\s*prime|hotstar|disney|spotify|bookmyshow|pvr|inox|gaming'),
        ('Education', r'course|fees|college|university|school|coaching|udemy|coursera|nptel'),
        ('Groceries', r'blinkit|zepto|grofer|kirana|vegetable|grocery|supermarket'),
        ('Bills & EMI', r'emi|loan|insurance|premium|policy|lic|ppf|sip|mutual'),
        ('ATM / Cash', r'atm|cash\s*withdrawal|withdraw'),
        ('Recharge', r'recharge|topup|data\s*pack|mobile\s*recharge'),
    ]
    for cat_name, pattern in categories:
        if re.search(pattern, text, re.IGNORECASE):
            return cat_name
    return 'Other'


def parse_bank_sms(text: str, sender: str = '', title: str = '') -> Optional[dict]:
    """Parse a bank transaction SMS. Returns structured dict or None."""
    combined = f'{title} {text}'.strip()
    if not combined:
        return None

    amount_matches = _AMOUNT_PATTERN.findall(combined)
    if not amount_matches:
        return None

    try:
        amount = float(amount_matches[0].replace(',', ''))
    except ValueError:
        return None

    is_debit = bool(_DEBIT_KEYWORDS.search(combined))
    is_credit = bool(_CREDIT_KEYWORDS.search(combined))
    txn_type = 'debit' if is_debit else ('credit' if is_credit else 'debit')

    balance = None
    bal_match = _BALANCE_PATTERN.search(combined)
    if bal_match:
        try:
            balance = float(bal_match.group(1).replace(',', ''))
        except ValueError:
            pass

    merchant = None
    merchant_match = _MERCHANT_PATTERN.search(combined)
    if merchant_match:
        raw = merchant_match.group(1).strip()
        raw = re.sub(r'\s+\d+.*$', '', raw).strip()
        if 2 < len(raw) < 60:
            merchant = raw.title()

    account_last4 = None
    acc_match = _ACCOUNT_PATTERN.search(combined)
    if acc_match:
        account_last4 = acc_match.group(1)

    upi_ref = None
    upi_match = _UPI_REF_PATTERN.search(combined)
    if upi_match:
        upi_ref = upi_match.group(1)

    transaction_date = None
    date_match = _DATE_PATTERN.search(combined)
    if date_match:
        transaction_date = date_match.group(1)

    category = _categorise_merchant(merchant, combined)

    result = {
        'amount': amount,
        'type': txn_type,
        'merchant': merchant,
        'account_last4': account_last4,
        'balance': balance,
        'upi_ref': upi_ref,
        'transaction_date': transaction_date,
        'raw_text': combined[:500],
        'source': 'bank_sms',
        'category': category,
        'sender': sender or title,
    }

    logger.info(
        f"[SMS_PARSER] Parsed {txn_type} ₹{amount}"
        f"{' at ' + merchant if merchant else ''}"
        f"{' (bal: ₹' + str(balance) + ')' if balance else ''}"
    )
    return result


async def parse_bank_sms_with_llm_fallback(
    text: str,
    sender: str = '',
    title: str = '',
) -> Optional[dict]:
    """Regex first, LLM fallback for unusual formats. No extra API key needed."""
    result = parse_bank_sms(text, sender=sender, title=title)
    if result:
        return result

    try:
        from core.llm.provider_router import HybridLLMClient
        from core.utils.json_parser import parse_json_response
        client = HybridLLMClient(default_task='extraction')
        prompt = f"""You are a bank SMS parser. Extract transaction data from this SMS.

SMS: "{text}"
Sender: "{sender}"

Return ONLY valid JSON or null if not a bank transaction:
{{
  "amount": <number>,
  "type": "debit" or "credit",
  "merchant": "<name or null>",
  "account_last4": "<4 digits or null>",
  "balance": <number or null>,
  "category": "<Food & Dining|Shopping|Transport|Healthcare|Utilities|Entertainment|Groceries|Bills & EMI|Other>"
}}"""
        response = await client.generate(prompt)
        parsed = parse_json_response(response)
        if isinstance(parsed, dict) and 'amount' in parsed:
            parsed['source'] = 'bank_sms_llm'
            parsed['raw_text'] = text[:500]
            parsed['sender'] = sender
            return parsed
    except Exception as e:
        logger.warning(f"[SMS_PARSER] LLM fallback failed: {e}")

    return None

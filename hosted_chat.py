import json
import logging
from datetime import datetime, timezone
from threading import Lock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from assistant_chat import ModelUnavailable, SCHEMA


MODEL = "qwen/qwen3.8-27b"
CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_DAILY_LIMIT = 10
logger = logging.getLogger(__name__)
HTTP_MESSAGES = {
    401: "Η Groq δεν δέχτηκε το κλειδί της εφαρμογής.",
    403: "Η Groq δεν επέτρεψε την πρόσβαση στο μοντέλο.",
    429: "Η Groq περιόρισε προσωρινά τις κλήσεις. Δοκιμάστε ξανά αργότερα.",
}
ACCESS_MESSAGES = {
    "model_terms_required": "Η Groq ζητά αποδοχή των όρων του μοντέλου.",
    "model_permission_blocked_org": "Το μοντέλο δεν επιτρέπεται στις ρυθμίσεις του οργανισμού Groq.",
    "model_permission_blocked_project": "Το μοντέλο δεν επιτρέπεται στις ρυθμίσεις του project Groq.",
    "cloudflare_1010": "Η υπηρεσία απέρριψε τη σύνδεση του Streamlit προς τη Groq.",
}


def access_error_code(error):
    try:
        body = error.read(8192)
    except OSError:
        return "response_unreadable"
    if b"error code: 1010" in body.lower():
        return "cloudflare_1010"
    try:
        code = json.loads(body)["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return "unspecified"
    if isinstance(code, str) and code in ACCESS_MESSAGES:
        return code
    return "unspecified"


class DailyBudget:
    def __init__(self):
        self.lock = Lock()
        self.day = None
        self.used = 0

    def reserve(self, limit):
        today = datetime.now(timezone.utc).date()
        with self.lock:
            if self.day != today:
                self.day = today
                self.used = 0
            if self.used >= limit:
                raise ModelUnavailable("Ο Βοηθός έφτασε το ημερήσιο όριο ερωτήσεων.")
            self.used += 1


budget = DailyBudget()


def hosted_answer(messages, *, token, daily_limit=DEFAULT_DAILY_LIMIT):
    if not token:
        raise ModelUnavailable("Η σύνδεση του Βοηθού με το online μοντέλο εκκρεμεί.")
    budget.reserve(daily_limit)
    payload = {
        "model": MODEL,
        "messages": messages,
        "temperature": 0.1,
        "max_completion_tokens": 600,
        "reasoning_effort": "none",
        "stream": False,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "thesis_answer", "strict": True, "schema": SCHEMA},
        },
    }
    request = Request(
        CHAT_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "Thesis-Alert-Dashboard/0.7",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=45) as response:
            choice = json.load(response)["choices"][0]
            if choice.get("finish_reason") == "length":
                logger.warning("Groq completion stopped at output limit")
                raise ModelUnavailable("Η απάντηση διακόπηκε λόγω μήκους. Δοκιμάστε μια πιο συγκεκριμένη ερώτηση.")
            return json.loads(choice["message"]["content"])
    except HTTPError as error:
        message = HTTP_MESSAGES.get(error.code, f"Το online μοντέλο δεν είναι διαθέσιμο (Groq HTTP {error.code}).")
        if error.code == 403:
            with error:
                code = access_error_code(error)
            logger.warning("Groq HTTP 403 [%s]", code)
            message = ACCESS_MESSAGES.get(code, message)
        raise ModelUnavailable(message) from error
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        raise ModelUnavailable("Το online μοντέλο δεν είναι διαθέσιμο αυτή τη στιγμή.") from error

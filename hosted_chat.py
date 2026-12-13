import json
from datetime import datetime, timezone
from threading import Lock
from urllib.request import Request, urlopen

from assistant_chat import ModelUnavailable, SCHEMA


MODEL = "Qwen/Qwen3-32B"
CHAT_URL = "https://router.huggingface.co/v1/chat/completions"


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


def hosted_answer(messages, *, token, daily_limit=50):
    if not token:
        raise ModelUnavailable("Η σύνδεση του Βοηθού με το online μοντέλο εκκρεμεί.")
    budget.reserve(daily_limit)
    payload = {
        "model": MODEL,
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": 600,
        "stream": False,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "thesis_answer", "strict": True, "schema": SCHEMA},
        },
    }
    request = Request(
        CHAT_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=45) as response:
            reply = json.load(response)["choices"][0]["message"]["content"]
            return json.loads(reply)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        raise ModelUnavailable("Το online μοντέλο δεν είναι διαθέσιμο αυτή τη στιγμή.") from error

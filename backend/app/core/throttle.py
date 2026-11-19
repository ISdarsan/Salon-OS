"""Small in-process abuse limiter for exact-match lookups (customer and account lookups).

Exact lookups are the only cross-branch way to learn that a customer or account exists, so a signed-in user must not be
able to run them as an enumeration oracle (for example by scripting phone numbers). Each acting person gets a fixed
allowance per sliding window; beyond it the API answers 429 with a Retry-After header. Every lookup is also audited
with a hash of the searched value.

Limits of this design (documented in the acceptance report): the counters live in the memory of one API process, so
with N workers the effective allowance is N times larger, and they reset when the process restarts. A shared store
(for example Redis or a database counter) is the follow-up if the product is deployed with many workers.
"""

import threading
import time
import uuid
from collections import defaultdict, deque

from app.core.errors import AppError

WINDOW_SECONDS = 600
MAX_LOOKUPS_PER_WINDOW = 20


class TooManyRequestsError(AppError):
    status_code = 429
    code = "too_many_requests"
    message = "Too many lookups. Wait a few minutes and try again."


_lock = threading.Lock()
_hits: dict[tuple[uuid.UUID, str], deque[float]] = defaultdict(deque)


def check_lookup_allowance(actor: uuid.UUID, kind: str, *, now: float | None = None) -> None:
    """Record one lookup for `actor` and refuse it when the allowance for the window is used up."""
    moment = time.monotonic() if now is None else now
    with _lock:
        window = _hits[(actor, kind)]
        while window and moment - window[0] >= WINDOW_SECONDS:
            window.popleft()
        if len(window) >= MAX_LOOKUPS_PER_WINDOW:
            retry = max(1, int(WINDOW_SECONDS - (moment - window[0])))
            raise TooManyRequestsError(headers={"Retry-After": str(retry)})
        window.append(moment)


def reset_lookup_allowance() -> None:
    """For tests."""
    with _lock:
        _hits.clear()

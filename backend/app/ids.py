"""The one definition of a valid session id, used by every route and provider.

A session id becomes part of a file path, so it is checked before it is used anywhere.
"""

from __future__ import annotations

import re

SESSION_ID_RE = re.compile(r"^[0-9a-fA-F-]{8,64}$")


def is_valid_session_id(sid: str) -> bool:
    return SESSION_ID_RE.match(sid) is not None

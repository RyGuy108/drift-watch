"""Remove secrets and personal details before anything is stored.

Runs locally on every string a snapshot keeps (tree text, sample values).
Shapes hold no values at all, so this matters most for UI trees, whose
names and values are whatever was on screen.
"""

import re

PATTERNS = [
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")),
    ("api-key", re.compile(r"\b(sk|pk|rk)-(live|test|proj|ant)?[-_]?[A-Za-z0-9_-]{16,}\b")),
    ("github-token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("aws-key", re.compile(r"\b(AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("google-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}")),
    ("url-secret", re.compile(r"(?i)([?&](?:token|key|secret|sig|signature|password|code|auth)=)[^&\s#]+")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("iban", re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b")),
    ("card", re.compile(r"\b\d(?:[ -]?\d){12,18}\b")),
    ("phone", re.compile(r"(?<![\w+])(?:\+\d{1,3}[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}\b|\+\d{8,14}\b")),
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
]

SECRET_KEYS = re.compile(r"(?i)(pass(word|wd)?|secret|token|api[-_]?key|auth|cookie|session|credential|private)")


def _luhn(digits):
    total, alt = 0, False
    for d in reversed(digits):
        n = int(d)
        if alt:
            n = n * 2 - 9 if n > 4 else n * 2
        total, alt = total + n, not alt
    return total % 10 == 0


def scrub_text(text, counts=None):
    def sub(kind, rx, s):
        def repl(m):
            if kind == "card":
                digits = re.sub(r"\D", "", m.group(0))
                if not 13 <= len(digits) <= 19 or not _luhn(digits):
                    return m.group(0)
            if counts is not None:
                counts[kind] = counts.get(kind, 0) + 1
            if kind == "url-secret":
                return m.group(1) + "[REDACTED]"
            return f"[{kind.upper()}]"
        return rx.sub(repl, s)

    for kind, rx in PATTERNS:
        text = sub(kind, rx, text)
    return text


def scrub(value, counts=None, key=None):
    """Scrub a JSON value in place of a copy. Values under secret-looking keys are dropped."""
    if counts is None:
        counts = {}
    if key is not None and SECRET_KEYS.search(key) and isinstance(value, (str, int, float)):
        counts["secret-field"] = counts.get("secret-field", 0) + 1
        return "[SECRET-FIELD]"
    if isinstance(value, dict):
        return {k: scrub(v, counts, k) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub(v, counts) for v in value]
    if isinstance(value, str):
        return scrub_text(value, counts)
    return value

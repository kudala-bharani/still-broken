"""Pure predicates for the sealed GitHub study. Never evaluate or render source text."""

from __future__ import annotations

from hashlib import sha256
import re

SENSITIVE = re.compile(
    r"\b(?:CVE-\d+|GHSA-|vulnerabilit(?:y|ies)|exploit|arbitrary code|code injection|"
    r"denial of service|security advisory|RCE|ReDoS|privilege escalation|remote code execution|"
    r"prototype pollution)\b|-----BEGIN [A-Z ]*PRIVATE KEY|(?:github_pat_|gh[pousr]_|"
    r"sk-)[a-zA-Z_0-9-]{20,}|\b(?:password|token|secret|api[_-]?key|"
    r"authorization)['\"]?[ \t]*[:=][ \t]*['\"]?(?:bearer\s+)?[^\s'\"]{8,}|--(?:password|token|"
    r"secret|api[_-]?key)\s+['\"]?[A-Za-z0-9+/._-]{8,}|\bBearer\s+[A-Za-z0-9+/._-]{12,}",
    re.I,
)
ADDITIONAL = re.compile(
    r"\b(?:cve[ -]?\d|ghsa-|cwe-|cyber(?:security|attack)?|vulnerab\w*|insecure|security|"
    r"exploit\w*|unsafe deseriali[sz]ation|remote execution|"
    r"shell injection|(?:sql|command|code|template|script|prompt) injection|"
    r"xss|cross[- ]site|csrf|ssrf|(?:re)?dos attack|(?:re)?dos vulnerability|denial[- ]of[- ]service|"
    r"directory traversal|path traversal|pwn\w*|malware|ransomware|backdoor|trojan|passwords?|"
    r"credentials?|privilege escalation|authentication bypass|"
    r"unauthorized access|(?:secret|private|api)[-_ ]?keys?|"
    r"crypto\w*|cipher\w*|cryptanalysis|elliptic curve|key exchange|hash collision|openssl|"
    r"enc(?:rypt\w*)|decrypt\w*|signatures? verification|"
    r"diffie[- ]hellman|sha[-_ ]?(?:1|2|3|224|256|384|512)|"
    r"md5|aes|rsa|dsa|ecd\w*|ml-kem|(?:ssh|tls|ssl)[- ](?:key|certificate|protocol)s?)\b|"
    r"(?i:GHSA-|CVE[- ]\d|CWE-\d)|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|"
    r"\b(?:gh[pousr]_|github_pat_|sk-)[a-z0-9_-]{15,}|-----BEGIN [^\r\n-]*PRIVATE KEY-----",
    re.I,
)
CLOSE = re.compile(
    r"\b(?:fix(?:es|ed)?|close[sd]?|resolve[sd]?)\b[\s:*_~-]*(?:(?:issue|bug)\s*:?\s*)?"
    r"\[?(?:(?:(?P<slug>[a-z0-9_.-]+/[a-z0-9_.-]+))?#|"
    r"https://github\.com/(?P<urlslug>[a-z0-9_.-]+/[a-z0-9_.-]+)/issues/)"
    r"(?P<n>[1-9][0-9]{0,9})(?![0-9A-Za-z_/])",
    re.I,
)


def normalized(title: str, body: str | None) -> str:
    """Match intake when no extra linked context is supplied."""
    if not isinstance(title, str) or (body is not None and not isinstance(body, str)):
        raise ValueError("Expected title and body text.")
    return "\n\n".join(s.strip() for s in (title, body or "") if s.strip())


def fingerprint(title: str, body: str | None) -> str:
    return sha256(normalized(title, body).encode("utf-8")).hexdigest()


def sensitive(text: str) -> bool:
    return bool(SENSITIVE.search(text) or ADDITIONAL.search(text))


def withhold(title: str, body: str | None) -> bool:
    """Group A keeps these cases in its denominator. B and C withhold them before matching."""
    text = normalized(title, body)
    body = body or ""
    return (
        not title.strip()
        or len(title) > 512
        or len(body) > 32_000
        or len(title.strip()) + len(body) > 31_980
        or not 4 <= len(text) <= 32_000
        or "\0" in title + body
        or sensitive(text)
    )


def references(repo: str, title: str, body: str | None) -> list[int]:
    """Return same-repository closing references in textual order."""
    candidates = {}
    for match in CLOSE.finditer(title + "\n" + (body or "")):
        slug = match["slug"] or match["urlslug"] or repo
        if slug.lower() == repo.lower():
            candidates[int(match["n"])] = None
    return list(candidates)

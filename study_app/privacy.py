"""What may leave the machine: the sensitive-word filter and command display."""
import re

MAX_CMD_CHARS = 80

# Whole words only (letters on both sides disqualify): "bypass", "keyboard" and
# "monkey" pass, while "api_key", "GITHUB_TOKEN" and "--password" are caught.
# Also caught: user:pass@host URLs, private-key file names, and any 32+ char run
# of [A-Za-z0-9_-] (typical of API tokens and hashes).
SENSITIVE_RE = re.compile(
    r"(?<![a-z])(?:token|secret|bearer|passw(?:or)?d|passphrase|pass|key|"
    r"credential|authorization|id_(?:rsa|ed25519|ecdsa))s?(?![a-z])"
    r"|://[^/\s:@]+:[^/\s@]+@"
    r"|[A-Za-z0-9_\-]{32,}",
    re.IGNORECASE,
)


def is_sensitive(text):
    return bool(text) and bool(SENSITIVE_RE.search(text))


def safe_text(text):
    """Text that goes to Notion passes the same filter as topics."""
    return "(hidden: looks sensitive)" if is_sensitive(text) else text


def display_command(cmd):
    """Text allowed to go to Notion, or None if the command looks sensitive."""
    if is_sensitive(cmd):
        return None  # counted, but never sent anywhere
    text = cmd.strip()
    if not text:
        return None
    first_line = text.splitlines()[0]
    if "\n" in text or len(first_line) > MAX_CMD_CHARS:
        return first_line[:MAX_CMD_CHARS] + "…"
    return first_line


def is_own_command(cmd):
    """The tool's own commands (study ..., park ...) are ignored, also after VAR=x."""
    words = cmd.split()
    while words and "=" in words[0]:
        words.pop(0)
    return bool(words) and words[0] in ("study", "park")

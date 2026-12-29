"""What may leave the machine: the sensitive-word filter and command display."""
import re

MAX_CMD_CHARS = 80

# Whole words only (letters on both sides disqualify): "bypass", "keyboard" and
# "monkey" pass, while "api_key", "GITHUB_TOKEN" and "--password" are caught.
# Also caught: user:pass@host URLs, private-key file names, and any 32+ char run
# of [A-Za-z0-9_-] (typical of API tokens and hashes).
SENSITIVE_RE = re.compile(
    r"(?<![a-z])(?:token|secret|bearer|passw(?:or)?d|passphrase|"
    r"credential|authorization|id_(?:rsa|ed25519|ecdsa))s?(?![a-z])"
    # "pass" / "key" alone are ordinary words ("Primary key", "two-pass"): they
    # count only when they look like a setting or an option.
    r"|(?:api|private|secret|access|auth|ssh)[-_ ]?keys?(?![a-z])"
    r"|_(?:pass|key)(?![a-z])"
    r"|(?<![a-z])(?:pass|key)(?:=|:)(?=\S)"
    r"|(?<!\S)--?(?:pass|key)(?![a-z-])"
    r"|://[^/\s:@]+:[^/\s@]+@"
    r"|[A-Za-z0-9_\-]{32,}",
    re.IGNORECASE,
)


# Passwords given to a tool on its command line. Checked for commands only, because
# "-p" or "user%x" in a window title means nothing.
COMMAND_SECRET_RE = re.compile(
    r"(?<![\w-])(?:sshpass|htpasswd)(?![\w-])"
    r"|(?i:https?://[^/\s'\"]+@)"                       # token or user inside a web URL
    r"|(?<![\w-])ssh-keygen\b.*\s-[NP](?:\s|\S)"         # passphrase
    r"|(?<![\w-])net(?:\.exe)?\s+(?:user|use)\s+\S+\s+(?!/)\S"
    r"|(?<![\w-])kerbrute\S*\b.*\b(?:passwordspray|bruteuser|bruteforce)\b"
    # an HTTP header whose name looks like a credential: -H 'X-Api-Token: ...'
    r"|(?<![\w-])(?:-H|--header)(?:\s+|=)?['\"]?"
    r"(?i:[\w-]*(?:auth|token|key|secret|session|cookie|pass)[\w-]*)\s*:"
    r"|(?i:pass(?:word|wd)?=)|(?<![A-Za-z])(?:\w+_)?(?:PWD|PASS)="
    r"|(?<![\w-])(?:mysql|mariadb|mysqldump)\b.*\s-p\S"
    r"|(?<![\w-])(?:evil-winrm|crackmapexec|cme|nxc|netexec|hydra|medusa|"
    r"docker\s+login|podman\s+login)\b.*\s-p(?:\s|\S)"
    r"|(?<![\w-])(?:ldapsearch|ldapmodify|ldapadd)\b.*\s-w\s*\S"
    r"|(?<![\w-])(?:smbclient|rpcclient|smbmap|net)\b.*\s-U\s*['\"]?[^\s'\"]*%"
    r"|(?<![\w-])(?:curl|wget)\b.*\s(?:-u|--user)[\s=]*['\"]?[^\s'\":]+:"
    r"|(?<![\w-])(?:zip|unzip)\b.*\s-P\s*\S|(?<![\w-])7z[a]?\b.*\s-p\S"
    r"|\s/p:\S"
    r"|\|\s*sudo\s+-S"
    r"|(?<![\w-])redis-cli\b.*\s-a\s*\S"
    r"|(?<![\w-])(?:echo|printf)\b.*\|\s*su(?![\w-])"
    r"|(?i:cookie:\s*\S)"
    r"|(?<![\w-])openssl\b.*\s-k\s+\S"
    r"|(?<![\w/.:])[\w.\-]+/[\w.\-$]+:[^\s/@]+@[\w.\-]+"   # impacket DOMAIN/user:pass@host
)


def is_sensitive(text):
    return bool(text) and bool(SENSITIVE_RE.search(text))


def safe_text(text):
    """Text that goes to Notion passes the same filter as topics."""
    return "(hidden: looks sensitive)" if is_sensitive(text) else text


def display_command(cmd, max_chars=MAX_CMD_CHARS):
    """Text allowed to go to Notion, or None if the command looks sensitive."""
    if is_sensitive(cmd) or COMMAND_SECRET_RE.search(cmd):
        return None  # counted, but never sent anywhere
    text = cmd.strip()
    if not text:
        return None
    first_line = text.splitlines()[0]
    if "\n" in text or len(first_line) > max_chars:
        return first_line[:max_chars] + "…"
    return first_line


def is_own_command(cmd):
    """The tool's own commands (study ..., park ...) are ignored, also after VAR=x."""
    words = cmd.split()
    while words and "=" in words[0]:
        words.pop(0)
    return bool(words) and words[0] in ("study", "park")

"""check: what the login service runs (auto-close and upload retry)."""
from ..expiry import maintenance
from ..registry import command


@command("check", help="auto-close an expired session and retry queued uploads", group="setup")
def cmd_check(_args):
    maintenance(retry=True)

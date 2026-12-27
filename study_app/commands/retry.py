"""retry-failed: upload again the sessions Notion rejected."""
from .. import state
from ..closing.session import requeue_failed, retry_queued
from ..registry import command


@command("retry-failed", help="upload the rejected sessions again (after fixing the cause)",
         group="diagnostics")
def cmd_retry_failed(_args):
    with state.upload_lock(wait=True):
        n = requeue_failed()
        if not n:
            print("No rejected sessions.")
            return
        print(f"Retrying {n} rejected session(s)...")
        retry_queued()

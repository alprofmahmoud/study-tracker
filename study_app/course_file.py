"""The one place that edits courses.toml: atomic write, timestamped backup, restore."""
import os
import shutil
from datetime import datetime

import study_courses as sc

from . import settings
from .settings import cfg


def write_text_atomic(path, text):
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    try:
        shutil.copymode(path, tmp)
    except OSError:
        pass
    os.replace(tmp, path)


class TomlEdit:
    """Append an entry with a backup; `restore()` puts the old file back."""

    def __init__(self, path, old_text):
        self.path, self.old_text = path, old_text
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        self.bak = settings.BACKUP_DIR / f"{path.name}.{stamp}.bak"

    def apply(self, entry):
        self.bak.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        shutil.copy2(self.path, self.bak)
        old = self.old_text
        write_text_atomic(self.path, old + ("" if old.endswith("\n") else "\n") + entry)

    def restore(self):
        shutil.copy2(self.bak, self.path)

    def validated(self, cid):
        """Reload the edited file; problems NEW since the edit (empty list = valid)."""
        new = sc.load_config(self.path)
        bad = [e for e in new.errors if e not in cfg().errors]
        return bad if (cid not in new.courses or bad) else []

"""setup-notion: add the missing optional columns to the Logbook database."""
import urllib.error

from ..notion.client import describe_error
from ..notion.columns import OPTIONAL_SCHEMA, REQUIRED_COLUMNS, add_missing_columns, db_columns
from ..registry import command
from ..settings import notion_opt


@command("setup-notion", help="add the missing optional Notion columns", group="setup")
def cmd_setup_notion(_args):
    """Idempotent and additive."""
    if not notion_opt("enabled"):
        print("Notion is off ([notion] enabled = false in courses.toml).")
        return
    try:
        have = db_columns()
    except (urllib.error.URLError, OSError, KeyError, ValueError) as e:
        print(f"Could not read the Logbook database: {describe_error(e)}")
        return
    missing_required = [c for c in REQUIRED_COLUMNS if c not in have]
    if missing_required:
        print("REQUIRED columns missing (create them by hand, the tool will not): "
              + ", ".join(missing_required))
    for k, v in OPTIONAL_SCHEMA.items():
        if k in have and have[k]["type"] != next(iter(v)):
            print(f"WARNING wrong column type: {k} is '{have[k]['type']}', expected "
                  f"'{next(iter(v))}' (Notion will reject it; the row is saved without it)")
    add = {k: v for k, v in OPTIONAL_SCHEMA.items() if k not in have}
    if not add:
        print("All optional columns already exist.")
        return
    try:
        add_missing_columns(add)
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"Notion refused the new columns: {describe_error(e)}")
        return
    print("Added columns: " + ", ".join(add))

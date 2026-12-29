"""Notion database ids and column names. Both come from courses.toml ([notion] and
[notion.columns]). The Logbook keeps only what is useful in a table view; everything
else (cycles, windows, puzzles, evidence, resources, files) is in the page body."""
from ..settings import column, notion_opt


class NotionConfigError(ValueError):
    """courses.toml is incomplete: the upload stays queued until it is fixed."""


def _database(key):
    value = notion_opt(key).strip()
    if not value:
        raise NotionConfigError(f"[notion] {key} is empty in courses.toml "
                                "(or set [notion] enabled = false)")
    return value


def logbook_db():
    return _database("logbook_db_id")


def parking_db():
    return _database("parking_db_id")


# Logbook DB, REQUIRED: the row is not saved without them (the recap uses
# Started and Stopped At).
P_SESSION = column("session")
P_STARTED = column("started")
P_DURATION = column("duration")
P_STOPPED_AT = column("stopped_at")
REQUIRED_COLUMNS = [P_SESSION, P_STARTED, P_STOPPED_AT]

# Logbook DB, OPTIONAL: a rejected column is dropped and the row is still saved;
# `study setup-notion` creates the missing ones.
P_COURSE = column("course")              # select: the course id (e.g. L1-15-122)
P_UNIT = column("unit")                  # text
P_TOPIC = column("topic")                # text
P_COMMIT_MSG = column("commit_message")  # text: the commit subject
P_COMMIT = column("commit")              # URL: opens the commit on GitHub
OPTIONAL_SCHEMA = {
    P_DURATION: {"number": {}},
    P_COURSE: {"select": {}}, P_UNIT: {"rich_text": {}}, P_TOPIC: {"rich_text": {}},
    P_COMMIT_MSG: {"rich_text": {}}, P_COMMIT: {"url": {}},
}

# Parking DB
PK_IDEA = column("idea")
PK_STATUS = column("status")
PK_CAPTURED = column("captured")
PK_SESSION = column("idea_session")

MAX_BODY_BLOCKS = 100   # Notion accepts up to 100 child blocks per request
TEXT_LIMIT = 2000       # one rich_text item holds at most 2000 chars

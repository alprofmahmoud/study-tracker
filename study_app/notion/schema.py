"""Notion database ids and column names in one place: rename a column in Notion ->
change it here. The Logbook keeps only what is useful in a table view; everything
else (cycles, windows, puzzles, evidence, resources, files) is in the page body."""

LOGBOOK_DB_ID = "4327bba9bba681d792c5d6820756e1bb"
PARKING_DB_ID = "4327bba9bba6814e8697c504643d3ba3"

# Logbook DB, REQUIRED: the row is not saved without them (the recap uses
# Started and Stopped At).
P_SESSION = "Session"
P_STARTED = "Started"
P_DURATION = "Duration (h)"
P_STOPPED_AT = "Stopped At"
REQUIRED_COLUMNS = [P_SESSION, P_STARTED, P_STOPPED_AT]

# Logbook DB, OPTIONAL: a rejected column is dropped and the row is still saved;
# `study setup-notion` creates the missing ones.
P_COURSE = "Course"              # select: the course id (e.g. L1-15-122)
P_UNIT = "Unit"                  # text
P_TOPIC = "Topic"                # text
P_COMMIT_MSG = "Commit Message"  # text: the commit subject
P_COMMIT = "Commit"              # URL: opens the commit on GitHub
OPTIONAL_SCHEMA = {
    P_DURATION: {"number": {}},
    P_COURSE: {"select": {}}, P_UNIT: {"rich_text": {}}, P_TOPIC: {"rich_text": {}},
    P_COMMIT_MSG: {"rich_text": {}}, P_COMMIT: {"url": {}},
}

# Parking DB
PK_IDEA = "Idea"
PK_STATUS = "Status"
PK_CAPTURED = "Captured"
PK_SESSION = "Session"

MAX_BODY_BLOCKS = 100   # Notion accepts up to 100 child blocks per request
TEXT_LIMIT = 2000       # one rich_text item holds at most 2000 chars

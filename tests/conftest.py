import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# The tests use the REAL study_courses / study_git. tests/fakes is only used by
# the tests that start a child process and put it on the path themselves.
sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="study-test-")
os.environ["STUDY_STATE_DIR"] = str(Path(_TMP) / "state")
os.environ["STUDY_CONFIG"] = str(ROOT / "tests" / "courses.test.toml")
os.environ["STUDY_TEST_WORK"] = str(Path(_TMP) / "work")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def clean_state():
    from study_app import settings
    import shutil
    shutil.rmtree(settings.STATE_DIR, ignore_errors=True)
    yield
    shutil.rmtree(settings.STATE_DIR, ignore_errors=True)

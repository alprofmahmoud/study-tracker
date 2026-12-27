"""Notion column maintenance (doctor / setup-notion)."""
from .client import request
from .schema import LOGBOOK_DB_ID, OPTIONAL_SCHEMA, REQUIRED_COLUMNS

__all__ = ["db_columns", "add_missing_columns", "REQUIRED_COLUMNS", "OPTIONAL_SCHEMA"]


def db_columns():
    return request("GET", f"databases/{LOGBOOK_DB_ID}", timeout=20).get("properties", {})


def add_missing_columns(columns):
    request("PATCH", f"databases/{LOGBOOK_DB_ID}", {"properties": columns}, timeout=30)

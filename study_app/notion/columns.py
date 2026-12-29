"""Notion column maintenance (doctor / setup-notion)."""
from .client import request
from .schema import OPTIONAL_SCHEMA, REQUIRED_COLUMNS, logbook_db

__all__ = ["db_columns", "add_missing_columns", "REQUIRED_COLUMNS", "OPTIONAL_SCHEMA"]


def db_columns():
    return request("GET", f"databases/{logbook_db()}", timeout=20).get("properties", {})


def add_missing_columns(columns):
    request("PATCH", f"databases/{logbook_db()}", {"properties": columns}, timeout=30)

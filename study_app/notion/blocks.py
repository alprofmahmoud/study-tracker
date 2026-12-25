"""Builders for Notion blocks. Pure functions, no I/O."""
from .schema import TEXT_LIMIT

CODE_BLOCK_CHARS = 1800   # code blocks are cut on line borders below the 2000 limit
PLAIN_TABLE_COL = 60


def rich(text):
    return [{"type": "text", "text": {"content": text[:TEXT_LIMIT]}}]


def _block(kind, text):
    return {"object": "block", "type": kind, kind: {"rich_text": rich(text)}}


def bullet(text):
    return _block("bulleted_list_item", text)


def paragraph(text):
    return _block("paragraph", text)


def heading(text, level=2):
    return _block(f"heading_{level}", text)


def callout(text):
    parts = [text[i:i + TEXT_LIMIT] for i in range(0, len(text), TEXT_LIMIT)]
    return {"object": "block", "type": "callout",
            "callout": {"icon": {"type": "emoji", "emoji": "📌"},
                        "rich_text": [{"type": "text", "text": {"content": x}} for x in parts]}}


def toggles(title, children, size=100):
    """One toggle, or several numbered ones: Notion takes 100 children per block."""
    groups = [children[i:i + size] for i in range(0, len(children), size)]
    out = []
    for n, group in enumerate(groups, 1):
        name = title if len(groups) == 1 else f"{title} ({n}/{len(groups)})"
        out.append({"object": "block", "type": "toggle",
                    "toggle": {"rich_text": rich(name), "children": group}})
    return out


def link_paragraph(text, url):
    item = {"type": "text", "text": {"content": text[:TEXT_LIMIT]}}
    if url:
        item["text"]["link"] = {"url": url}
    return {"object": "block", "type": "paragraph", "paragraph": {"rich_text": [item]}}


def code_blocks(text):
    chunks, cur = [], ""
    for line in text.splitlines():
        if cur and len(cur) + len(line) + 1 > CODE_BLOCK_CHARS:
            chunks.append(cur)
            cur = ""
        cur += ("\n" if cur else "") + line[:CODE_BLOCK_CHARS]
    if cur:
        chunks.append(cur)
    return [{"object": "block", "type": "code",
             "code": {"rich_text": rich(x), "language": "plain text"}} for x in chunks]


def cell(x):
    """One table cell: text, or (text, url) for a link. Empty text = empty cell."""
    text, url = x if isinstance(x, tuple) else (x, None)
    text = "" if text is None else str(text)
    if not text:
        return []
    item = {"type": "text", "text": {"content": text[:TEXT_LIMIT]}}
    if url:
        item["text"]["link"] = {"url": url}
    return [item]


def table(rows, plain=False):
    """rows[0] is the header. A real Notion table, or (plain=True, the fallback when
    Notion refused tables) the same rows as aligned text in code blocks."""
    width = max(len(r) for r in rows)
    rows = [list(r) + [""] * (width - len(r)) for r in rows]
    if plain:
        return _plain_table(rows, width)
    return [{"object": "block", "type": "table",
             "table": {"table_width": width, "has_column_header": True, "has_row_header": False,
                       "children": [{"object": "block", "type": "table_row",
                                     "table_row": {"cells": [cell(c) for c in r]}}
                                    for r in rows]}}]


def _plain_table(rows, width):
    txt = [[(c[0] if isinstance(c, tuple) else str(c or "")) for c in r] for r in rows]
    w = [min(max(len(r[i]) for r in txt), PLAIN_TABLE_COL) for i in range(width)]
    lines = [" | ".join(x[:PLAIN_TABLE_COL].ljust(w[i]) for i, x in enumerate(r)).rstrip()
             for r in txt]
    lines.insert(1, "-+-".join("-" * n for n in w))
    return code_blocks("\n".join(lines))

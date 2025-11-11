import re
from dataclasses import dataclass
from typing import List, Optional

CHECK_ITEM_RE = re.compile(
    r"""
    ^(?P<indent>[ \t]*)           # leading spaces/tabs
    [-*]\s*                       # dash/bullet
    \[(?P<mark>[ xX])\]\s*        # checkbox [ ] or [x]
    (?P<text>.*?)                 # item text (non-greedy)
    (?:\s*✅\s*(?P<date>\d{4}-\d{2}-\d{2}))?   # optional '✅ YYYY-MM-DD'
    \s*$                          # eol
    """,
    re.VERBOSE,
)

# Fallback: plain bullet without a checkbox, treated as an unchecked item
BULLET_ITEM_RE = re.compile(
    r"""
    ^(?P<indent>[ \t]*)           # leading spaces/tabs
    [-*]\s+                       # dash/bullet and at least one space
    (?P<text>.*?)                  # item text (non-greedy)
    (?:\s*✅\s*(?P<date>\d{4}-\d{2}-\d{2}))?   # optional '✅ YYYY-MM-DD'
    \s*$                          # eol
    """,
    re.VERBOSE,
)

def _indent_level(indent: str, tabsize: int = 4) -> int:
    # Convert tabs to spaces, then compute level by multiples of 4 spaces.
    spaces = 0
    for ch in indent:
        spaces += tabsize if ch == "\t" else 1
    # level 1 == top; so 0 spaces -> level 1, 4 spaces -> level 2, etc.
    return (spaces // 4) + 1

@dataclass
class Item:
    level: int                 # 1 for top-level, 2+ for nested
    checked: bool              # True if [x]
    text: str                  # summary text (markdown stripped lightly)
    date: Optional[str] = None # YYYY-MM-DD if present

def parse_markdown_checklist(md: str) -> List[Item]:
    items: List[Item] = []
    for line in md.splitlines():
        m = CHECK_ITEM_RE.match(line)
        is_checkbox = True
        if not m:
            m = BULLET_ITEM_RE.match(line)
            if not m:
                continue
            is_checkbox = False
        level = _indent_level(m.group("indent"))
        checked = (m.group("mark").lower() == "x") if is_checkbox else False
        # Keep text but strip bold/italics markdown markers; keep the words.
        raw = m.group("text").strip()
        clean = re.sub(r"[*_`]+", "", raw).strip()
        date = m.group("date")
        items.append(Item(level=level, checked=checked, text=clean, date=date))
    return items


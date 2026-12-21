"""Parse the text PoE2 puts on the clipboard when you hover an item and press Ctrl+C
(or Ctrl+Alt+C for the advanced version)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

SEPARATOR = "--------"

_STACK_RE = re.compile(r"^Stack Size:\s*([\d.,\s\u00a0]+)\s*(?:/\s*[\d.,\s\u00a0]+)?$", re.I)
_LEVEL_RE = re.compile(r"^Level:\s*(\d+)", re.I)
_ITEM_LEVEL_RE = re.compile(r"^Item Level:\s*(\d+)", re.I)
_TIER_RE = re.compile(r"\(Tier\s*(\d+)\)", re.I)


@dataclass
class ParsedItem:
    item_class: str
    rarity: str
    name: str
    base: str
    quantity: int = 1
    gem_level: int | None = None
    item_level: int | None = None
    corrupted: bool = False
    unidentified: bool = False
    raw: str = field(default="", repr=False)

    @property
    def display_name(self) -> str:
        if self.rarity.lower() in ("rare", "unique") and self.base and self.base != self.name:
            return f"{self.name} ({self.base})"
        if self.gem_level is not None and "level" not in self.name.lower():
            return f"{self.name} (Level {self.gem_level})"
        return self.name

    @property
    def is_unique_priced_by_name(self) -> bool:
        return self.rarity.lower() == "unique" and not self.unidentified


def _to_int(text: str) -> int | None:
    digits = re.sub(r"[^\d]", "", text)
    return int(digits) if digits else None


def parse_item(text: str) -> ParsedItem | None:
    """Return a ParsedItem, or None if the text is not a PoE item copy."""
    if not text or "Rarity:" not in text:
        return None
    lines = [ln.strip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    lines = [ln for ln in lines if ln != ""]

    item_class = ""
    rarity = ""
    idx = 0
    # Header: "Item Class: X" then "Rarity: Y" (item class may be missing in some copies)
    for idx, ln in enumerate(lines[:4]):
        if ln.lower().startswith("item class:"):
            item_class = ln.split(":", 1)[1].strip()
        elif ln.lower().startswith("rarity:"):
            rarity = ln.split(":", 1)[1].strip()
            break
    else:
        return None
    if not rarity:
        return None

    name_lines: list[str] = []
    for ln in lines[idx + 1:]:
        if ln.startswith(SEPARATOR):
            break
        name_lines.append(ln)
    if not name_lines:
        return None

    name = name_lines[0]
    base = name_lines[1] if len(name_lines) > 1 else name_lines[0]

    item = ParsedItem(item_class=item_class, rarity=rarity, name=name, base=base, raw=text)

    for ln in lines[idx + 1 + len(name_lines):]:
        m = _STACK_RE.match(ln)
        if m:
            q = _to_int(m.group(1))
            if q:
                item.quantity = q
            continue
        m = _LEVEL_RE.match(ln)
        if m and item.gem_level is None:
            item.gem_level = int(m.group(1))
            continue
        m = _ITEM_LEVEL_RE.match(ln)
        if m:
            item.item_level = int(m.group(1))
            continue
        low = ln.lower()
        if low == "corrupted":
            item.corrupted = True
        elif low == "unidentified":
            item.unidentified = True
    return item


def norm(name: str) -> str:
    """Normalise a name for matching: lowercase letters and digits only."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def lookup_keys(item: ParsedItem) -> list[str]:
    """Normalised names to try against the price tables, best first."""
    keys: list[str] = []
    if item.gem_level is not None:
        keys.append(norm(f"{item.name} level {item.gem_level}"))
        keys.append(norm(f"{item.name} {item.gem_level}"))
    keys.append(norm(item.name))
    if item.base and item.base != item.name and item.rarity.lower() not in ("rare", "magic"):
        keys.append(norm(item.base))
    seen, out = set(), []
    for k in keys:
        if k and k not in seen:
            seen.add(k)
            out.append(k)
    return out

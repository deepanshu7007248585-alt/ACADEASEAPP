"""
services/text_cleaner.py
Cleans messy PDF text from Indian college academic calendars.
Handles: broken lines, junk sections, inconsistent month names, encoding issues.
"""

import re
import logging

logger = logging.getLogger("acadease.cleaner")

# Months in various formats found in Indian college calendars
MONTH_ALIASES = {
    "jan": "January", "feb": "February", "mar": "March",
    "apr": "April", "may": "May", "jun": "June",
    "jul": "July", "aug": "August", "sep": "September",
    "oct": "October", "nov": "November", "dec": "December",
    # Hindi/transliterated variants sometimes found
    "sept": "September", "aug.": "August", "jan.": "January",
    "feb.": "February", "mar.": "March", "apr.": "April",
    "oct.": "October", "nov.": "November", "dec.": "December",
}

# Lines containing these strings are almost always irrelevant
JUNK_PATTERNS = [
    r"nirf ranking",
    r"naac grade",
    r"established in",
    r"affiliated to",
    r"all rights reserved",
    r"page \d+ of \d+",
    r"^\s*\d+\s*$",           # standalone page numbers
    r"www\.\S+",              # URLs
    r"©\s*\d{4}",             # copyright
    r"chairman|director|registrar|principal",
    r"phone\s*:\s*[\d\-]+",
    r"email\s*:\s*\S+@\S+",
    r"address\s*:",
    r"^[\-=_]{3,}$",          # divider lines like ----
    r"academic calendar \d{4}",  # title lines
    r"^sl\.?\s*no\.?",        # table headers
    r"^s\.?\s*no\.?",
    r"^sr\.?\s*no\.?",
]


def normalize_months(text: str) -> str:
    """Expand abbreviated month names to full names."""
    def replace_month(m):
        key = m.group(0).rstrip(".").lower()
        return MONTH_ALIASES.get(key, m.group(0))

    # Match abbreviated months (case-insensitive)
    pattern = r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\b"
    return re.sub(pattern, replace_month, text, flags=re.IGNORECASE)


def remove_junk_lines(lines: list[str]) -> list[str]:
    """Filter out lines that are clearly not calendar events."""
    clean = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        is_junk = any(
            re.search(p, stripped, re.IGNORECASE) for p in JUNK_PATTERNS
        )
        if not is_junk:
            clean.append(stripped)
    return clean


def fix_broken_lines(lines: list[str]) -> list[str]:
    """
    Merge lines that were split mid-sentence by PDF layout.
    Heuristic: a line that starts with a lowercase letter OR is very short
    and the previous line doesn't end with a date indicator → merge.
    """
    merged = []
    for line in lines:
        if (
            merged
            and line
            and line[0].islower()
            and not re.match(r"^\d", line)
            and len(merged[-1]) < 120
        ):
            merged[-1] = merged[-1] + " " + line
        else:
            merged.append(line)
    return merged


def fix_encoding_artifacts(text: str) -> str:
    """Fix common PDF encoding issues."""
    replacements = {
        "\x0c": "\n",        # form feed → newline
        "\xa0": " ",         # non-breaking space
        "\u2013": "-",       # en dash
        "\u2014": "-",       # em dash
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\"â€\"": "-",          # UTF-8 misread em dash
        "â€™": "'",
        "Â": "",             # common garbage byte
    }
    for bad, good in replacements.items():
        text = text.replace(bad, good)
    return text


def clean_text(raw_text: str) -> str:
    """
    Master cleaning pipeline.
    Input: raw PDF text
    Output: clean, line-by-line text ready for event extraction.
    """
    logger.info(f"[Cleaner] Input length: {len(raw_text)}")

    # Step 1: Fix encoding
    text = fix_encoding_artifacts(raw_text)

    # Step 2: Normalize months
    text = normalize_months(text)

    # Step 3: Split into lines
    lines = text.splitlines()
    logger.info(f"[Cleaner] Lines before cleaning: {len(lines)}")

    # Step 4: Remove junk
    lines = remove_junk_lines(lines)

    # Step 5: Fix broken lines
    lines = fix_broken_lines(lines)

    # Step 6: Remove duplicate consecutive lines
    seen = set()
    deduped = []
    for line in lines:
        key = re.sub(r"\s+", " ", line.lower().strip())
        if key not in seen:
            seen.add(key)
            deduped.append(line)

    result = "\n".join(deduped)
    logger.info(f"[Cleaner] Output length: {len(result)}, Lines: {len(deduped)}")
    return result

"""Extract stage: read the raw Virginia Department of Elections results CSV.

The source file has an unusual layout:

* Row 1 holds candidate names (the first two cells are blank).
* Row 2 holds party labels.
* Every later row starts with a level marker (``State``, ``Locality`` or
  ``Precinct``), then a name, then one vote count per candidate, then the
  total votes cast.

This module turns that layout into a flat table with readable column names.
Values are kept as strings so the transform stage decides how to handle
missing or invalid numbers.
"""

from pathlib import Path

import pandas as pd

LEVEL_COL = "level"
NAME_COL = "name"
TOTAL_COL = "total_votes"
HEADER_ROWS = 2


def candidate_column_name(full_name: str) -> str:
    """Turn a candidate header into a short snake_case column name.

    Middle initials are dropped and the first name is removed, so
    ``"Kamala D. Harris"`` becomes ``"harris"`` and ``"Claudia De la Cruz"``
    becomes ``"de_la_cruz"``. Single-word headers such as ``"Write-Ins"``
    are kept whole (``"write_ins"``).
    """
    words = full_name.split()
    if len(words) > 1:
        # Drop the first name and any middle initials such as "D.".
        words = [w for w in words[1:] if not (len(w) == 2 and w.endswith("."))]
    return "_".join(words).replace("-", "_").lower()


def build_column_names(candidate_header: list[str]) -> list[str]:
    """Build column names from the first header row of the raw file."""
    names = [LEVEL_COL, NAME_COL]
    for cell in candidate_header[2:]:
        cell = cell.strip()
        if cell.lower() == "total votes cast":
            names.append(TOTAL_COL)
        else:
            names.append(candidate_column_name(cell))
    return names


def extract(path: str | Path) -> pd.DataFrame:
    """Read the raw results CSV and return one row per State/Locality/Precinct line.

    Args:
        path: Location of the raw CSV file.

    Returns:
        A DataFrame with columns ``level``, ``name``, one column per candidate
        and ``total_votes``. Every value is a string with surrounding spaces
        removed; blank cells stay as empty strings.

    Raises:
        FileNotFoundError: If ``path`` does not exist.
        ValueError: If the file has no data rows or no ``Total Votes Cast`` column.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Input file not found: {path}")

    raw = pd.read_csv(path, header=None, dtype=str, keep_default_na=False)
    if len(raw) <= HEADER_ROWS:
        raise ValueError(f"{path} has no data rows below the two header rows")

    columns = build_column_names(raw.iloc[0].tolist())
    if TOTAL_COL not in columns:
        raise ValueError(f"{path} has no 'Total Votes Cast' column")

    data = raw.iloc[HEADER_ROWS:].copy()
    data.columns = columns
    data = data.apply(lambda col: col.str.strip())
    return data.reset_index(drop=True)

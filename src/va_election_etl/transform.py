"""Transform stage: clean precinct rows and summarize results by locality.

Transformations, in order:

1. **Rebuild the hierarchy.** Precinct rows do not name their county or city,
   so each one is assigned the locality of the ``Locality`` row above it.
2. **Fix data types and reject invalid rows.** Vote counts become integers.
   A row is rejected if a count is missing, not a whole number, negative, or
   if the candidate votes do not add up to the reported total.
3. **Remove duplicates.** Only the first copy of each (locality, precinct)
   pair is kept.
4. **Add calculated fields.** Precinct type (regular or provisional), vote
   shares for the two leading candidates, the margin and the winner.
5. **Summarize by locality**, then **reconcile** each summary with the
   official locality totals in the source file.
"""

from dataclasses import dataclass, field

import pandas as pd

from va_election_etl.extract import LEVEL_COL, NAME_COL, TOTAL_COL

LOCALITY_COL = "locality"
PRECINCT_COL = "precinct"
REASON_COL = "reject_reason"
DEM, REP = "harris", "trump"


@dataclass
class TransformResult:
    """Everything the transform stage produces."""

    precincts: pd.DataFrame
    localities: pd.DataFrame
    rejected: pd.DataFrame
    metrics: dict = field(default_factory=dict)


LABEL_COLS = {LEVEL_COL, NAME_COL, LOCALITY_COL, PRECINCT_COL, "precinct_type", "precinct_count"}


def vote_columns(df: pd.DataFrame) -> list[str]:
    """Return the candidate vote columns: every non-label column before ``total_votes``."""
    cols = list(df.columns)
    return [c for c in cols[: cols.index(TOTAL_COL)] if c not in LABEL_COLS]


def assign_localities(raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Give each precinct row the name of the locality listed above it.

    Returns:
        ``(precincts, official_localities)``: the precinct rows with a new
        ``locality`` column and the name column renamed to ``precinct``, and
        the official ``Locality`` subtotal rows from the source file.
    """
    df = raw.copy()
    is_locality = df[LEVEL_COL] == "Locality"
    df[LOCALITY_COL] = df[NAME_COL].where(is_locality).ffill()

    precincts = df[df[LEVEL_COL] == "Precinct"].drop(columns=LEVEL_COL)
    precincts = precincts.rename(columns={NAME_COL: PRECINCT_COL})
    ordered = [LOCALITY_COL, PRECINCT_COL] + [c for c in precincts.columns if c not in (LOCALITY_COL, PRECINCT_COL)]

    official = df[is_locality].drop(columns=[LEVEL_COL, LOCALITY_COL])
    official = official.rename(columns={NAME_COL: LOCALITY_COL})
    return precincts[ordered].reset_index(drop=True), official.reset_index(drop=True)


def clean_vote_counts(precincts: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Convert vote counts to integers and split off rows that fail validation.

    Returns:
        ``(valid, rejected)``. ``rejected`` keeps the original values and adds
        a ``reject_reason`` column explaining the first problem found.
    """
    count_cols = vote_columns(precincts) + [TOTAL_COL]
    numeric = precincts[count_cols].apply(pd.to_numeric, errors="coerce")

    reason = pd.Series("", index=precincts.index)
    checks = [
        (precincts[LOCALITY_COL].isna(), "precinct listed before any locality"),
        (precincts[count_cols].eq("").any(axis=1), "missing vote count"),
        (numeric.isna().any(axis=1), "non-numeric vote count"),
        ((numeric % 1 != 0).any(axis=1), "non-integer vote count"),
        ((numeric < 0).any(axis=1), "negative vote count"),
        (numeric[count_cols[:-1]].sum(axis=1) != numeric[TOTAL_COL], "candidate votes do not sum to total"),
    ]
    # Record only the first failing check for each row.
    for failed, message in checks:
        reason = reason.mask(failed & (reason == ""), message)

    bad = reason != ""
    rejected = precincts[bad].assign(**{REASON_COL: reason[bad]})
    valid = precincts[~bad].copy()
    valid[count_cols] = numeric.loc[~bad].astype(int)
    return valid.reset_index(drop=True), rejected.reset_index(drop=True)


def drop_duplicate_precincts(precincts: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Keep the first row for each (locality, precinct) pair.

    Returns:
        The de-duplicated rows and how many duplicates were removed.
    """
    deduped = precincts.drop_duplicates(subset=[LOCALITY_COL, PRECINCT_COL], keep="first")
    return deduped.reset_index(drop=True), len(precincts) - len(deduped)


def add_vote_shares(df: pd.DataFrame) -> pd.DataFrame:
    """Add ``harris_pct``, ``trump_pct``, ``margin_pct`` (Harris minus Trump) and ``winner``.

    Shares are percentages of all votes cast, rounded to 2 decimals. A row
    with zero votes gets shares of 0 and a winner of ``"none"``.
    """
    out = df.copy()
    total = out[TOTAL_COL].where(out[TOTAL_COL] > 0)
    out[f"{DEM}_pct"] = (100 * out[DEM] / total).round(2).fillna(0.0)
    out[f"{REP}_pct"] = (100 * out[REP] / total).round(2).fillna(0.0)
    out["margin_pct"] = (out[f"{DEM}_pct"] - out[f"{REP}_pct"]).round(2)

    candidates = vote_columns(df)
    out["winner"] = out[candidates].idxmax(axis=1)
    out.loc[out[TOTAL_COL] == 0, "winner"] = "none"
    return out


def add_precinct_type(precincts: pd.DataFrame) -> pd.DataFrame:
    """Label each precinct ``provisional`` (a provisional-ballot bucket) or ``regular``."""
    out = precincts.copy()
    is_provisional = out[PRECINCT_COL].str.contains("provisional", case=False)
    out.insert(2, "precinct_type", is_provisional.map({True: "provisional", False: "regular"}))
    return out


def summarize_by_locality(precincts: pd.DataFrame) -> pd.DataFrame:
    """Sum votes for each locality and compute its shares, margin and winner."""
    count_cols = vote_columns(precincts) + [TOTAL_COL]
    summary = precincts.groupby(LOCALITY_COL, sort=True)[count_cols].sum()
    summary.insert(0, "precinct_count", precincts.groupby(LOCALITY_COL).size())
    return add_vote_shares(summary.reset_index())


def reconcile(summary: pd.DataFrame, official: pd.DataFrame) -> pd.DataFrame:
    """Compare each locality's summed total with the official locality total.

    Adds ``official_total_votes`` and ``matches_official`` columns. A mismatch
    means some of that locality's precinct rows were rejected or removed.
    """
    official_totals = pd.to_numeric(official.set_index(LOCALITY_COL)[TOTAL_COL], errors="coerce")
    out = summary.copy()
    out["official_total_votes"] = out[LOCALITY_COL].map(official_totals).astype("Int64")
    out["matches_official"] = out[TOTAL_COL] == out["official_total_votes"]
    return out


def transform(raw: pd.DataFrame) -> TransformResult:
    """Run every transformation on the extracted rows.

    Args:
        raw: Output of :func:`va_election_etl.extract.extract`.

    Returns:
        A :class:`TransformResult` with cleaned precinct rows, the locality
        summary, the rejected rows and counts for the run metrics.
    """
    precincts, official = assign_localities(raw)
    valid, rejected = clean_vote_counts(precincts)
    deduped, duplicates = drop_duplicate_precincts(valid)
    cleaned = add_vote_shares(add_precinct_type(deduped))
    summary = reconcile(summarize_by_locality(cleaned), official)

    metrics = {
        "rows_read": len(raw),
        "precinct_rows_read": len(precincts),
        "precinct_rows_rejected": len(rejected),
        "duplicate_precincts_removed": duplicates,
        "precincts_written": len(cleaned),
        "localities_written": len(summary),
        "localities_not_matching_official": int((~summary["matches_official"]).sum()),
    }
    return TransformResult(cleaned, summary, rejected, metrics)

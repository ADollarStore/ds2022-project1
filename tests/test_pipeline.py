"""Automated tests for the Virginia election ETL pipeline.

All tests use ``tests/fixtures/sample.csv``. It has 2 localities and
9 precinct rows, with these planted problems:

* ``201 - Atlantic`` appears twice (a duplicate).
* ``202 - Greenbackville`` has a blank Trump count (missing value).
* ``203 - Georgetown`` reports a total of 9999 that its candidate votes don't add up to.
* ``301 - Ivy`` has ``abc`` as its Trump count (non-numeric value).

That leaves 5 valid precincts: 3 in Accomack County and 2 in Albemarle County.
"""

import json
from pathlib import Path

import pandas as pd
import pytest

from va_election_etl.extract import extract
from va_election_etl.load import LOCALITIES_FILE, METRICS_FILE, PRECINCTS_FILE, load
from va_election_etl.pipeline import run_pipeline
from va_election_etl.transform import transform

SAMPLE = Path(__file__).parent / "fixtures" / "sample.csv"
CANDIDATES = ["harris", "trump", "stein", "oliver", "west", "de_la_cruz", "write_ins"]


@pytest.fixture
def raw():
    return extract(SAMPLE)


@pytest.fixture
def result(raw):
    return transform(raw)


def test_extract_reads_all_rows_with_expected_columns(raw):
    """Sample file -> 12 data rows (1 State, 2 Locality, 9 Precinct) with snake_case columns."""
    assert list(raw.columns) == ["level", "name", *CANDIDATES, "total_votes"]
    assert len(raw) == 12
    assert raw["level"].value_counts().to_dict() == {"Precinct": 9, "Locality": 2, "State": 1}

    first_precinct = raw.iloc[2]
    assert first_precinct["name"] == "101 - Chincoteague"
    assert first_precinct["harris"] == "776"
    assert first_precinct["total_votes"] == "2199"


def test_extract_missing_file_raises_clear_error(tmp_path):
    """A path that does not exist -> FileNotFoundError naming the file."""
    with pytest.raises(FileNotFoundError, match="nope.csv"):
        extract(tmp_path / "nope.csv")


def test_transform_assigns_locality_types_and_vote_shares(result):
    """Chincoteague -> Accomack County, regular, 35.29% Harris / 63.94% Trump, won by Trump."""
    precincts = result.precincts.set_index("precinct")

    row = precincts.loc["101 - Chincoteague"]
    assert row["locality"] == "Accomack County"
    assert row["precinct_type"] == "regular"
    assert row["harris"] == 776 and row["total_votes"] == 2199
    assert row["harris_pct"] == 35.29
    assert row["trump_pct"] == 63.94
    assert row["margin_pct"] == -28.65
    assert row["winner"] == "trump"

    assert precincts.loc["Provisional", "precinct_type"] == "provisional"
    assert precincts.loc["202 - University", "locality"] == "Albemarle County"
    assert pd.api.types.is_integer_dtype(result.precincts["harris"])


def test_transform_removes_duplicate_precinct(result):
    """'201 - Atlantic' appears twice in the input -> kept once, 1 duplicate counted."""
    assert (result.precincts["precinct"] == "201 - Atlantic").sum() == 1
    assert result.metrics["duplicate_precincts_removed"] == 1


def test_invalid_and_missing_values_are_rejected_with_reasons(result):
    """Blank, non-numeric and mismatched-total rows -> rejected with a reason, not kept."""
    reasons = dict(zip(result.rejected["precinct"], result.rejected["reject_reason"]))
    assert reasons == {
        "202 - Greenbackville": "missing vote count",
        "203 - Georgetown": "candidate votes do not sum to total",
        "301 - Ivy": "non-numeric vote count",
    }
    assert not result.precincts["precinct"].isin(reasons).any()
    assert result.metrics["precinct_rows_rejected"] == 3


def test_locality_summary_flags_mismatch_with_official_totals(result):
    """Rejected rows make summed totals fall short of the official totals -> matches_official is False."""
    summary = result.localities.set_index("locality")
    assert summary.loc["Accomack County", "total_votes"] == 3220
    assert summary.loc["Accomack County", "official_total_votes"] == 4563
    assert not summary["matches_official"].any()
    assert result.metrics["localities_not_matching_official"] == 2


def test_load_writes_expected_fields_and_values(result, tmp_path):
    """load() -> CSVs and metrics JSON in the output folder with the expected columns and values."""
    written = load(result.precincts, result.localities, result.rejected, result.metrics, tmp_path)

    assert {p.name for p in written.values()} == {
        PRECINCTS_FILE, LOCALITIES_FILE, "rejected_rows.csv", METRICS_FILE,
    }
    saved = pd.read_csv(tmp_path / PRECINCTS_FILE)
    assert list(saved.columns) == [
        "locality", "precinct", "precinct_type", *CANDIDATES, "total_votes",
        "harris_pct", "trump_pct", "margin_pct", "winner",
    ]
    assert len(saved) == 5
    chincoteague = saved[saved["precinct"] == "101 - Chincoteague"].iloc[0]
    assert chincoteague["trump"] == 1406
    assert chincoteague["harris_pct"] == 35.29

    metrics = json.loads((tmp_path / METRICS_FILE).read_text())
    assert metrics["precincts_written"] == 5


def test_complete_pipeline_produces_expected_locality_summary(tmp_path):
    """Full run on the sample -> 2 locality rows with known totals, shares and winners."""
    metrics = run_pipeline(SAMPLE, tmp_path)

    summary = pd.read_csv(tmp_path / LOCALITIES_FILE)
    actual = summary[
        ["locality", "precinct_count", "harris", "trump", "total_votes", "harris_pct", "trump_pct", "margin_pct", "winner"]
    ].to_dict("records")
    assert actual == [
        {"locality": "Accomack County", "precinct_count": 3, "harris": 1089, "trump": 2106,
         "total_votes": 3220, "harris_pct": 33.82, "trump_pct": 65.4, "margin_pct": -31.58, "winner": "trump"},
        {"locality": "Albemarle County", "precinct_count": 2, "harris": 2754, "trump": 960,
         "total_votes": 3793, "harris_pct": 72.61, "trump_pct": 25.31, "margin_pct": 47.3, "winner": "harris"},
    ]
    assert metrics["rows_read"] == 12
    assert metrics["precincts_written"] == 5
    assert metrics["elapsed_seconds"] >= 0

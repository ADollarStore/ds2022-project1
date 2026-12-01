# Virginia 2024 Presidential Results: Containerized ETL Pipeline

DS 2022 Data Project 1. This pipeline takes the official precinct-level results of Virginia's 2024 presidential election, cleans and validates them, and produces analysis-ready tables:

- vote shares, margin and winner for every precinct
- a summary for each of Virginia's 133 counties and independent cities
- a check of every summary against the official locality totals

Everything runs in one Docker container. The output is written to a folder mounted from your machine, so it stays after the container exits.

## Architecture

![Architecture diagram](assets/architecture.svg)

| Stage | Module | What it does |
|---|---|---|
| Extract | [`extract.py`](src/va_election_etl/extract.py) | Reads the raw CSV, skips its two header rows (candidate names, then parties) and names columns from the candidate headers (`harris`, `trump`, …, `total_votes`). Values stay as text so the transform stage decides what counts as invalid. |
| Transform | [`transform.py`](src/va_election_etl/transform.py) | **1.** Gives each precinct its locality. The raw file only lists a `Locality` row above its precincts. **2.** Converts vote counts to integers and rejects rows that are missing, non-numeric, non-integer or negative, or whose candidate votes don't add up to the total. **3.** Removes duplicate precincts. **4.** Adds the precinct type (`regular` or `provisional`), `harris_pct`, `trump_pct`, `margin_pct` and `winner`. **5.** Sums votes by locality. **6.** Checks each locality's sum against the official total. |
| Load | [`load.py`](src/va_election_etl/load.py) | Writes three CSVs and a JSON file of run metrics to the output folder. |
| Runner | [`pipeline.py`](src/va_election_etl/pipeline.py) | Runs the three stages in order, then logs and saves the run metrics: rows read, rejected and written, duplicates and elapsed time. |

## Data source

- **Virginia Department of Elections, Historical Elections Database**: *2024 November General, President and Vice President*, results by precinct (election ID 161256). Downloaded as CSV from <https://historical.elections.virginia.gov/elections/view/161256>.
- The file is saved at [`data/va_2024_president_precincts.csv`](data/va_2024_president_precincts.csv) (2,803 rows, about 150 KB). It has 1 State row, 133 Locality rows and 2,669 Precinct rows. The results are certified and won't change, so this saved copy keeps runs repeatable.
- Election results are public records published by the Commonwealth of Virginia.

## Requirements

- Docker (Docker Desktop, Rancher Desktop or Docker Engine). Nothing else needs to be installed on the host.
- No accounts, API keys or environment variables are needed, so there is no `.env.example`.

## Build

From the repository root:

```bash
docker build -t va-election-etl .
```

## Run the pipeline (one command)

```bash
docker run --rm --user "$(id -u):$(id -g)" -v "$(pwd)/output:/app/output" va-election-etl
```

- The sample data is built into the image, so this needs only the output mount.
- `--user` makes the output files belong to you on Linux hosts. You can leave it out on macOS.
- To run on a different input file, mount its folder and pass `--input`:

```bash
docker run --rm -v "$(pwd)/data:/app/data:ro" -v "$(pwd)/output:/app/output" va-election-etl --input data/va_2024_president_precincts.csv --output-dir output
```

## Run the tests (inside the container)

```bash
docker run --rm --entrypoint pytest va-election-etl -v
```

pytest prints `PASSED` or `FAILED` for each test and exits with a non-zero status if any test fails.

## Output

Files are written to **`output/`** in the repository, through the bind mount `/app/output`. A copy of a full run is committed in [`expected_output/`](expected_output/).

| File | Contents |
|---|---|
| `precinct_results.csv` | One row per valid precinct (2,669): `locality`, `precinct`, `precinct_type`, votes for each candidate, `total_votes`, `harris_pct`, `trump_pct`, `margin_pct`, `winner` |
| `locality_summary.csv` | One row per locality (133): `precinct_count`, summed votes, shares, margin, winner, `official_total_votes`, `matches_official` |
| `rejected_rows.csv` | Rows that failed validation, with a `reject_reason`. This file is empty for the official data, which is clean. |
| `run_metrics.json` | Rows read, rejected and written, duplicates removed, localities that don't match the official totals, and elapsed time |

Example rows from `locality_summary.csv`:

```
locality,precinct_count,harris,trump,...,total_votes,harris_pct,trump_pct,margin_pct,winner,official_total_votes,matches_official
Accomack County,17,7374,9659,...,17176,42.93,56.24,-13.31,trump,17176,True
Albemarle County,31,44279,21513,...,67224,65.87,32.00,33.87,harris,67224,True
Alexandria City,33,62326,16112,...,80904,77.04,19.91,57.13,harris,80904,True
```

Results on the full data: all 2,669 precincts pass validation, and all 133 locality sums match the official totals. The statewide totals are Harris 2,335,395 and Trump 2,075,085, out of 4,505,941 votes. That matches the State row in the source. Harris won 43 localities and Trump won 90.

## Tests

The tests are in [`tests/test_pipeline.py`](tests/test_pipeline.py). They use [`tests/fixtures/sample.csv`](tests/fixtures/sample.csv), a small file with 2 localities and 9 precincts. Real rows are mixed with these planted problems:

- one duplicate precinct
- one blank vote count
- one non-numeric vote count (`abc`)
- one total that its candidate votes don't add up to

| Required case | Test | Checks |
|---|---|---|
| Extraction | `test_extract_reads_all_rows_with_expected_columns` | 12 rows, the expected column names and exact values |
| Transformation | `test_transform_assigns_locality_types_and_vote_shares`, `test_transform_removes_duplicate_precinct` | Chincoteague → Accomack County, 35.29% Harris / 63.94% Trump, margin −28.65; the duplicate is kept once |
| Invalid or missing data | `test_invalid_and_missing_values_are_rejected_with_reasons`, `test_extract_missing_file_raises_clear_error` | The 3 bad rows are rejected with specific reasons; a missing input file raises a clear error |
| Loading | `test_load_writes_expected_fields_and_values` | The saved CSV has the expected columns, 5 rows and the correct values |
| Complete pipeline | `test_complete_pipeline_produces_expected_locality_summary` | Exactly 2 summary rows with known totals, shares and winners |
| Reconciliation (extra) | `test_locality_summary_flags_mismatch_with_official_totals` | Rejected rows make the summed totals fall short of the official totals, so they are flagged |

## Running without Docker (optional, for development)

With [uv](https://docs.astral.sh/uv/):

```bash
uv run python -m va_election_etl.pipeline
```
```bash
uv run pytest -v
```

## Project layout

```
├── Dockerfile
├── pyproject.toml, uv.lock     # dependencies (pandas; pytest for dev)
├── data/                       # sample input
├── src/va_election_etl/        # extract.py, transform.py, load.py, pipeline.py
├── tests/                      # test_pipeline.py + fixtures/sample.csv
├── output/                     # written by the pipeline (git-ignored)
├── expected_output/            # committed copy of a full run
└── assets/architecture.svg
```

## Credits and license

- Data: Virginia Department of Elections (public records).
- Code: written for DS 2022 (Fall 2026) with help from Claude Code. Libraries: [pandas](https://pandas.pydata.org/) and [pytest](https://pytest.org/). The Dockerfile pattern follows Lab 09.
- Licensed under the Apache License 2.0. See [LICENSE](LICENSE).

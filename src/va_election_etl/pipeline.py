"""Run the full ETL pipeline: extract -> transform -> load.

Usage::

    python -m va_election_etl.pipeline --input data/va_2024_president_precincts.csv --output-dir output
"""

import argparse
import logging
import time
from pathlib import Path

from va_election_etl.extract import extract
from va_election_etl.load import load
from va_election_etl.transform import transform

DEFAULT_INPUT = Path("data/va_2024_president_precincts.csv")
DEFAULT_OUTPUT_DIR = Path("output")

log = logging.getLogger("va_election_etl")


def run_pipeline(input_path: str | Path, output_dir: str | Path) -> dict:
    """Extract the raw CSV, transform it and write the results.

    Returns:
        The run metrics, including elapsed time and the files written.
    """
    start = time.perf_counter()

    raw = extract(input_path)
    log.info("Extracted %d rows from %s", len(raw), input_path)

    result = transform(raw)
    log.info(
        "Transformed: %d precincts kept, %d rejected, %d duplicates removed",
        result.metrics["precincts_written"],
        result.metrics["precinct_rows_rejected"],
        result.metrics["duplicate_precincts_removed"],
    )

    metrics = {
        "input_file": str(input_path),
        **result.metrics,
        "elapsed_seconds": round(time.perf_counter() - start, 3),
    }
    written = load(result.precincts, result.localities, result.rejected, metrics, output_dir)
    for path in written.values():
        log.info("Wrote %s", path)
    return {**metrics, "files_written": [str(p) for p in written.values()]}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="raw results CSV")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="where to write results")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """Command-line entry point."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    metrics = run_pipeline(args.input, args.output_dir)
    log.info("Done in %.3f s", metrics["elapsed_seconds"])


if __name__ == "__main__":
    main()

"""Load stage: write the transformed tables and run metrics to an output directory.

In Docker this directory is mounted from the host, so the files remain after
the container exits.
"""

import json
from pathlib import Path

import pandas as pd

PRECINCTS_FILE = "precinct_results.csv"
LOCALITIES_FILE = "locality_summary.csv"
REJECTED_FILE = "rejected_rows.csv"
METRICS_FILE = "run_metrics.json"


def write_csv(df: pd.DataFrame, path: Path) -> Path:
    """Write ``df`` to ``path`` as CSV without the index and return the path."""
    df.to_csv(path, index=False, float_format="%.2f")
    return path


def load(
    precincts: pd.DataFrame,
    localities: pd.DataFrame,
    rejected: pd.DataFrame,
    metrics: dict,
    output_dir: str | Path,
) -> dict[str, Path]:
    """Save all pipeline outputs into ``output_dir``, creating it if needed.

    Returns:
        A mapping from output name to the file written.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    written = {
        "precincts": write_csv(precincts, output_dir / PRECINCTS_FILE),
        "localities": write_csv(localities, output_dir / LOCALITIES_FILE),
        "rejected": write_csv(rejected, output_dir / REJECTED_FILE),
    }
    metrics_path = output_dir / METRICS_FILE
    metrics_path.write_text(json.dumps(metrics, indent=2) + "\n")
    written["metrics"] = metrics_path
    return written

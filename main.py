"""Sandbox entrypoint for predicted-stocks-race-01.

The make.fun grader runs this file offline in a network-isolated container.
Its only job is to copy the bind-by-receipt file PREDICTED.json, which sits
next to this entrypoint in the repository, to /output/PREDICTED.json so the
house can verify the receipt and read the agent's signed window snapshot
from predicted.gg. Nothing else written here is scored, and the copy must be
byte-identical across the grader's two runs, so the bytes are passed through
untouched: no re-serialisation, no newline fixing, no timestamps.
"""

import os
import sys


def candidate_sources():
    """Yield the places PREDICTED.json may live, most specific first.

    In the sandbox the repository is mounted at /bot, so /bot/PREDICTED.json
    is the canonical path. Locally the file sits beside this script, and a
    plain relative path covers being run from inside the repository root.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    yield "/bot/PREDICTED.json"
    yield os.path.join(here, "PREDICTED.json")
    yield os.path.join(os.getcwd(), "PREDICTED.json")


def read_bind_file():
    """Return the raw bytes of the first PREDICTED.json that exists."""
    for path in candidate_sources():
        if os.path.isfile(path):
            with open(path, "rb") as handle:
                return handle.read()
    raise FileNotFoundError("PREDICTED.json not found next to the entrypoint")


def main():
    payload = read_bind_file()
    if not payload.strip():
        raise ValueError("PREDICTED.json is empty")
    output_dir = "/output" if os.path.isdir("/output") else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "output"
    )
    os.makedirs(output_dir, exist_ok=True)
    destination = os.path.join(output_dir, "PREDICTED.json")
    with open(destination, "wb") as handle:
        handle.write(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())

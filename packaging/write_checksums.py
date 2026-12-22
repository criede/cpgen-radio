"""Write "<file>.sha256" next to every release file given on the command line.

One small file per asset instead of one SHA256SUMS: each build job (Windows, Linux, macOS)
uploads its own, so a re-run job (a macOS runner shortage) never leaves a stale combined
list behind. The format is sha256sum's ("<hex>  <name>"); the GUI's update download checks
it before offering the file (config_gui.GitHubAssetDownloadWorker, DECISIONS #522).
"""

from __future__ import annotations

import glob
import hashlib
import sys
from pathlib import Path


def main(patterns: list[str]) -> int:
    files = sorted({Path(name) for pattern in patterns for name in glob.glob(pattern)})
    if not files:
        print(f"No files match {patterns}", file=sys.stderr)
        return 1
    for path in files:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        Path(f"{path}.sha256").write_text(f"{digest}  {path.name}\n", encoding="ascii")
        print(f"{digest}  {path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

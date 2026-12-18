#!/usr/bin/env python3
"""ZugaMind minimal demo, from a git clone: `python demo.py [--cycles N] [--live]`.

The demo itself lives in zugamind/demo.py so it also ships in the PyPI
package (`pip install zugamind && zugamind demo`). This file only runs it.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "zugamind"))

from demo import main  # noqa: E402  (zugamind/demo.py)

if __name__ == "__main__":
    sys.exit(main())

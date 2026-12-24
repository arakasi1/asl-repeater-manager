"""Run one test file the way tests/run.sh does: with cheap password hashing.

Every account a test creates or logs in costs a full-strength
scrypt hash (about 23 ms), which was a third of the suite's CPU time. No test
depends on the hash's strength, so the runner lowers scrypt's work factor for
its own process only; asl_rm/auth.py is unchanged and the plain unittest
commands still run at full strength.

Usage: python3 tests/run_file.py test_core.py               # or tests/test_core.py
       python3 tests/run_file.py gate/tests/test_reload.py
"""

import hashlib
import sys
import unittest
from pathlib import Path

_scrypt = hashlib.scrypt


def _cheap_scrypt(*args, **kwargs):
    return _scrypt(*args, **{**kwargs, "n": 16})


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    file = Path(sys.argv[1])
    if file.parts[0] == "gate":
        # The gate is a program of its own: its tests are a package under gate/ and see nothing of asl_rm.
        top = root / "gate"
        sys.path[0] = str(top)
        argv = ["-s", str(top / "tests"), "-t", str(top)]
    else:
        sys.path[:0] = [str(root), str(root / "tests")]
        argv = ["-s", str(root / "tests")]
    hashlib.scrypt = _cheap_scrypt
    unittest.main(module=None, argv=["run_file", "discover", *argv, "-p", file.name])


if __name__ == "__main__":
    main()

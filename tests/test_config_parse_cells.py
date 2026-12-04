import importlib
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _limit(env_value):
    env = dict(os.environ)
    if env_value is None:
        env.pop("MAX_PARSE_TABLE_CELLS", None)
    else:
        env["MAX_PARSE_TABLE_CELLS"] = env_value
    out = subprocess.run(
        [sys.executable, "-c", "import app.core.config as c; print(c.MAX_PARSE_TABLE_CELLS)"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return int(out.stdout.strip())


@pytest.mark.parametrize("value,expected", [
    (None, 4000), ("", 4000), ("abc", 4000), ("1e3", 4000), ("4000.5", 4000), ("0x10", 4000),
    ("-1", 4000), ("0", 4000), ("99999999999999999999", 4000), ("400001", 4000),
    (" 9 ", 9), ("1", 1), ("12000", 12000), ("400000", 400000),
])
def test_parse_cell_limit_env_is_safe(value, expected):
    assert _limit(value) == expected

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _bootstrap

_bootstrap.setup()


def pytest_configure(config):
    config.addinivalue_line("markers", "network: test makes a real internet request")

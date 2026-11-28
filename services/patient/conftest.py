"""
Patient Service conftest — adds the service root and shared library to sys.path.
"""

import sys
import os

SERVICE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(SERVICE_DIR, "..", ".."))
SHARED_DIR = os.path.join(PROJECT_ROOT, "shared")

for path in [PROJECT_ROOT, SERVICE_DIR, SHARED_DIR]:
    if path not in sys.path:
        sys.path.insert(0, path)

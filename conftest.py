"""
Root conftest.py — ensures the project root and shared library
are on sys.path so all services can resolve imports properly.
"""

import sys
import os

# Add the project root to sys.path
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# Add shared library to sys.path so `ccip_shared.*` imports work
SHARED_DIR = os.path.join(PROJECT_ROOT, "shared")
if SHARED_DIR not in sys.path:
    sys.path.insert(0, SHARED_DIR)

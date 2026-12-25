"""Backward-compatible import path for SQLite storage."""
import sys
from storage import sqlite as _sqlite
sys.modules[__name__] = _sqlite

"""Backward-compatible import path for Sportradar ingestion."""
import sys
from ingestion import sportradar as _sportradar
sys.modules[__name__] = _sportradar

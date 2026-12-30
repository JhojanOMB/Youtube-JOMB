"""Compatibility import for callers that previously used ``gui.main``."""
from qt_app import MainWindow, main

__all__ = ["MainWindow", "main"]

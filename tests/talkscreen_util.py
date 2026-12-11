"""Helpers the screen tests share (a stand-in file for tests/test_screen_talk.py, whose screen is gone; not a test file)."""
from test_screen_product import text  # noqa: F401  (the page's visible words)

TID = "talkturn-jonathan-0123456789abcdef"
TALK = "talk-record.js"   # the file the dock test loads before talk-dock.js: the page loads it just before the chat and the dock

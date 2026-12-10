"""Puts this folder on the import path so the demo tests can `import store`, `import clipboard`."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

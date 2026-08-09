import os
import sys

# Make `src/` importable for the test suite without an editable install.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

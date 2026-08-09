"""Command-line interface.

The CLI layer is intentionally thin: it parses arguments, opens
sessions, then delegates to the appropriate service. Each command lives
in its own module under :mod:`.commands` so adding a new flag is one
file rather than another ``elif`` in a long dispatcher.
"""

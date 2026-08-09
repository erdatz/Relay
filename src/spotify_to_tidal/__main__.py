"""Allow ``python -m spotify_to_tidal`` to launch the CLI."""

import sys

from .cli.app import main


if __name__ == "__main__":
    main()
    sys.exit(0)

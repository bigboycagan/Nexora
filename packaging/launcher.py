"""PyInstaller entry point: no arguments opens the command bar, arguments run the CLI."""

import sys

from nexora.cli import main

if __name__ == "__main__":
    sys.exit(main())

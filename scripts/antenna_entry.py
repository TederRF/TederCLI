"""Entry point for the frozen `antenna.exe` (PyInstaller)."""

import multiprocessing

from antenna_cli.cli import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()

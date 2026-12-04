import sys

from loam_validator.cli import main

# Guarded: on Windows, `grade --workers N` starts worker processes that
# re-import this module, and they must not run the CLI again.
if __name__ == "__main__":
    sys.exit(main())

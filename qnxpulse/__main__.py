"""Allow ``python3 -m qnxpulse`` from a checkout, with no installation step."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())

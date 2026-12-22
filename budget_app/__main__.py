"""`python -m budget_app` 으로 실행했을 때의 시작점."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())

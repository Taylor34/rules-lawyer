"""讓 `python -m rules_lawyer.ingest` 可以執行。"""

from .cli import main

raise SystemExit(main())

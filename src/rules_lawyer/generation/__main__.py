"""讓 `python -m rules_lawyer.generation` 可以執行。"""

from .cli import main

raise SystemExit(main())

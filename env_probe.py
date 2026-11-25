"""檢查 ANTHROPIC_API_KEY 與 ANTHROPIC_AUTH_TOKEN 是否存在。

各印一行「<變數名>=set」或「<變數名>=unset」，只印有沒有，不印值。
"""

import os

NAMES = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


def main() -> None:
    for name in NAMES:
        print(f"{name}={'set' if name in os.environ else 'unset'}")


if __name__ == "__main__":
    main()

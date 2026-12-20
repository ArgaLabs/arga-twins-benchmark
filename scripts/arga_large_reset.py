"""Use the installed Arga CLI entry point with a longer read timeout for large Scenario resets.

Run with the Python interpreter of the CLI installation. All argument
parsing, authentication, control operations and JSON output belong to Arga.
Only this CLI process is affected. No installed file is modified.
"""

import importlib
import sys
from typing import Any


def main() -> None:
    cli = importlib.import_module("arga_cli.main")
    if sys.argv[1:3] == ["twin-runs", "reset"]:
        init = cli.ApiClient.__init__

        def configure(client: Any, *args: Any, **kwargs: Any) -> None:
            init(client, *args, **kwargs)
            client._client.timeout.read = 600.0

        cli.ApiClient.__init__ = configure
    cli.main()


if __name__ == "__main__":
    main()

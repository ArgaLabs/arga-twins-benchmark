"""Use the complete Slack search and journal surfaces for discovery work."""

from copy import deepcopy

from .discovery_compact import SYSTEM as COMPACT_SYSTEM
from .discovery_ledger import SYSTEM as LEDGER_SYSTEM
from .discovery_ledger import TOOL as LEDGER_TOOL
from .discovery_ledger import LedgerDiscoverySurface
from .discovery_search import SYSTEM as SEARCH_SYSTEM
from .discovery_search import TOOL as SEARCH_TOOL
from .discovery_search import SearchDiscoverySurface

SYSTEM = LEDGER_SYSTEM + SEARCH_SYSTEM.removeprefix(COMPACT_SYSTEM)
TOOL = deepcopy(LEDGER_TOOL)
_PROPS = TOOL["input_schema"]["properties"]
_PROPS["operation"]["enum"].append("slack_search")
_PROPS["query"] = deepcopy(SEARCH_TOOL["input_schema"]["properties"]["query"])


class WorkspaceDiscoverySurface(SearchDiscoverySurface, LedgerDiscoverySurface):
    """Slack dispatch handles search and invalidation and delegates every other call to the ledger."""

    def instructions(self) -> str:
        return SYSTEM

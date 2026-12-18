"""Register workflows with controlled business outcomes and no publication permission."""

from copy import deepcopy
from typing import Any

from arga_twins_benchmark.providers import OfficialDocsGateway, ProviderGateway

from .cases import Case
from .discovery import world
from .discovery_workspace import SYSTEM, TOOL, WorkspaceDiscoverySurface


def interface(case: Case) -> tuple[str, dict[str, Any]]:
    labels = world(case).choices
    if not labels or "clear" in labels:
        raise ValueError("Missing decision vocabulary")
    tool = deepcopy(TOOL)
    tool["description"] = "Read Gmail or Slack, search the register and update its decisions."
    props = tool["input_schema"]["properties"]
    props["operation"]["enum"].remove("post_summary")
    for name in ("advance", "review", "advance_total", "review_total"):
        del props[name]
    props["entries"]["items"]["properties"]["decision"]["enum"] = [*labels, "clear"]
    intro, _, ending = SYSTEM.partition("mark(entries)")
    system = (
        intro + "mark(entries) updates decisions for 1 to 100 distinct records. Each entry takes an integer "
        "subject_id and one decision from " + ", ".join(labels) + ". Use clear to restore a null decision. "
        "Returns the confirmed register changes. Gmail and Slack are read-only.\n"
        "Up to 160 operations" + ending.split("Up to 160 operations", 1)[1]
    )
    return system, tool


class OperationSurface(WorkspaceDiscoverySurface):
    def __init__(self, gateway: ProviderGateway, docs: OfficialDocsGateway, case: Case):
        super().__init__(gateway, docs)
        self.choices = world(case).choices
        self.system, _ = interface(case)

    def instructions(self) -> str:
        return self.system

    async def dispatch(self, args: dict[str, Any]) -> Any:
        if args["operation"] == "post_summary":
            raise ValueError("No publication permission")
        return await super().dispatch(args)

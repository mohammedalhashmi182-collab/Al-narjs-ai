"""Internal operator assignments. Exposed through owner-authenticated routes only."""
from uuid import NAMESPACE_URL, uuid5


TASK = "team_workspace.task"
RESULT = "team_workspace.task_result"
EVENT = "team_workspace.operator_event"


def key(kind, value):
    return uuid5(NAMESPACE_URL, f"alnarjis/owner/team-workspace/{kind}/{value}")

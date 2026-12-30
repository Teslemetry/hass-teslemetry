"""Issue registry helpers for the pinned core base (HACS-only, TEMPORARY).

The integration imports this module as ``ir`` in place of
``homeassistant.helpers.issue_registry``. Core 2026.11 has no
``config_subentry_id`` on ``async_create_issue``, so this module drops that
keyword where core lacks it. Retire it once the floor reaches the first core
release which accepts it.
"""

import inspect
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir

_CORE_HAS_SUBENTRY_ISSUES = (
    "config_subentry_id" in inspect.signature(ir.async_create_issue).parameters
)


def __getattr__(name: str) -> Any:
    """Return core's issue registry name for everything this module lacks."""
    return getattr(ir, name)


@callback
def async_create_issue(
    hass: HomeAssistant,
    domain: str,
    issue_id: str,
    *,
    config_subentry_id: str | None = None,
    **kwargs: Any,
) -> None:
    """Create an issue, or replace an existing one."""
    if _CORE_HAS_SUBENTRY_ISSUES:
        kwargs["config_subentry_id"] = config_subentry_id
    ir.async_create_issue(hass, domain, issue_id, **kwargs)

"""Test the HACS-only issue helpers for the pinned core release."""

from pytest_homeassistant.common import MockConfigEntry

from custom_components.teslemetry import hacs_issue_registry
from custom_components.teslemetry.const import DOMAIN, SUBENTRY_TYPE_ENERGY_SITE
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir


def test_core_names_pass_through() -> None:
    """HA-13: names the module does not define, refreshes included, are core's own."""
    assert hacs_issue_registry.IssueSeverity is ir.IssueSeverity
    assert hacs_issue_registry.async_refresh_issues is ir.async_refresh_issues
    assert hacs_issue_registry.async_keep_issue is ir.async_keep_issue
    assert hacs_issue_registry.async_delete_issue is ir.async_delete_issue


async def test_create_issue_with_subentry(
    hass: HomeAssistant, issue_registry: ir.IssueRegistry
) -> None:
    """HA-13: an issue of a subentry is created on a core with or without the link.

    Core 2026.11 takes no ``config_subentry_id``, so passing it through would raise.
    """
    entry = MockConfigEntry(
        domain=DOMAIN,
        subentries_data=[
            ConfigSubentryData(
                subentry_type=SUBENTRY_TYPE_ENERGY_SITE,
                subentry_id="01MB23Y7001PSH1BT1W941K15C",
                title="Energy Site",
                unique_id="123456",
                data={},
            )
        ],
    )
    entry.add_to_hass(hass)

    hacs_issue_registry.async_create_issue(
        hass,
        DOMAIN,
        "energy_site_not_paired_123456",
        config_entry_id=entry.entry_id,
        config_subentry_id="01MB23Y7001PSH1BT1W941K15C",
        is_fixable=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key="energy_site_not_paired",
    )

    issue = issue_registry.async_get_issue(DOMAIN, "energy_site_not_paired_123456")
    assert issue is not None
    assert issue.config_entry_id == entry.entry_id

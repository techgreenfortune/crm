"""CRM-owned columns for the Sales MIS Google Sheet.

The sheet's Apps Script pulls order data from OpsGate and joins these columns onto it by
lead name (OpsGate stores it as the project's ``externalId``). Frappe stays the source of
truth for them, so nothing is copied into OpsGate.
"""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _

MAX_LEADS_PER_CALL = 500

# Reads across every lead regardless of hierarchy scope, so it's limited to roles that already
# see the whole org. The Apps Script calls it with the API key of a user holding one of these.
_ALLOWED_ROLES = ["System Manager", "Sales Head", "Sales Coordinator", "Management"]


@frappe.whitelist()
def get_mis_lead_fields(lead_names: str | list[str]) -> list[dict[str, Any]]:
	"""Return the MIS columns for each requested lead that exists.

	``lead_names`` is a list of CRM Lead names, or its JSON string when sent as a form/query
	parameter. Unknown names are skipped rather than raising, since the OpsGate side may hold
	projects created outside the CRM.
	"""
	_assert_allowed()
	names = _parse_lead_names(lead_names)
	if not names:
		return []

	leads = frappe.get_all(
		"CRM Lead",
		filters={"name": ["in", names]},
		fields=["name", "creation", "custom_sub_source", "custom_final_margin", "lead_owner"],
		order_by="name asc",
	)
	owner_names = _full_names({lead.lead_owner for lead in leads if lead.lead_owner})
	closures = _latest_expected_closures([lead.name for lead in leads])

	return [
		{
			"lead": lead.name,
			"lead_date": str(lead.creation),
			"sub_source": lead.custom_sub_source,
			"final_margin": lead.custom_final_margin,
			"sales_executive": owner_names.get(lead.lead_owner),
			"sales_executive_email": lead.lead_owner,
			"expected_closure_date": closures.get(lead.name),
		}
		for lead in leads
	]


# Not frappe.only_for: it skips the check whenever tests run, so the gate would go untested.
def _assert_allowed() -> None:
	if frappe.session.user != "Administrator" and set(_ALLOWED_ROLES).isdisjoint(frappe.get_roles()):
		frappe.throw(_("Not permitted to read Sales MIS lead fields"), frappe.PermissionError)


def _parse_lead_names(lead_names: str | list[str]) -> list[str]:
	if isinstance(lead_names, str):
		try:
			lead_names = json.loads(lead_names)
		except ValueError:
			frappe.throw(_("lead_names must be a JSON list of lead names"), frappe.ValidationError)
	if not isinstance(lead_names, list) or not all(isinstance(name, str) for name in lead_names):
		frappe.throw(_("lead_names must be a list of lead names"), frappe.ValidationError)
	names = list(dict.fromkeys(lead_names))
	if len(names) > MAX_LEADS_PER_CALL:
		frappe.throw(
			_("At most {0} leads per call").format(MAX_LEADS_PER_CALL),
			frappe.ValidationError,
		)
	return names


def _full_names(users: set[str]) -> dict[str, str]:
	if not users:
		return {}
	rows = frappe.get_all("User", filters={"name": ["in", list(users)]}, fields=["name", "full_name"])
	return {row.name: row.full_name for row in rows}


def _latest_expected_closures(lead_names: list[str]) -> dict[str, str]:
	"""Expected closure from each lead's most recent deal that has one set."""
	if not lead_names:
		return {}
	deals = frappe.get_all(
		"CRM Deal",
		filters={"lead": ["in", lead_names], "expected_closure_date": ["is", "set"]},
		fields=["lead", "expected_closure_date"],
		order_by="creation desc",
	)
	closures: dict[str, str] = {}
	for deal in deals:
		closures.setdefault(deal.lead, str(deal.expected_closure_date))
	return closures

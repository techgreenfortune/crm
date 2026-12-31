import frappe

from crm.integrations.aisensy.aisensy_handler import (
	is_aisensy_enabled as _is_enabled,
)
from crm.integrations.aisensy.aisensy_handler import (
	send_template_message,
)


@frappe.whitelist()
def is_aisensy_enabled() -> bool:
	return _is_enabled()


@frappe.whitelist()
def get_templates() -> list:
	settings = frappe.get_single("CRM AISensy Settings")
	return [row.template_name for row in settings.get("templates", []) if row.is_static or row.send_first_name]


def _get_template_row(template_name: str):
	settings = frappe.get_single("CRM AISensy Settings")
	for row in settings.get("templates", []):
		if row.template_name == template_name:
			return row
	return None


def _first_name(reference_doctype: str, reference_name: str) -> str:
	fallback = "user"
	if not (reference_doctype and reference_name):
		return fallback
	if reference_doctype not in ("CRM Lead", "CRM Deal"):
		return fallback
	return frappe.db.get_value(reference_doctype, reference_name, "first_name") or fallback


@frappe.whitelist()
def get_messages(reference_doctype: str, reference_name: str) -> list:
	return frappe.get_all(
		"CRM AISensy Message",
		filters={
			"reference_doctype": reference_doctype,
			"reference_name": reference_name,
		},
		fields=[
			"name",
			"to",
			"template_name",
			"media_filename",
			"variables",
			"status",
			"message_id",
			"triggered_by",
			"creation",
		],
		order_by="creation asc",
	)


@frappe.whitelist()
def send_message(
	reference_doctype: str,
	reference_name: str,
	to: str,
	template_name: str,
	variables: list | None = None,
	media_url: str | None = None,
	media_filename: str | None = None,
	source: str | None = None,
	buttons: list | None = None,
	attributes: dict | None = None,
	params_fallback_value: dict | None = None,
) -> dict:
	if not _is_enabled():
		frappe.throw(frappe._("AISensy integration is not enabled."))

	# Template-level attachment / first-name settings only fill in what the
	# caller didn't pass, so templates without them send exactly as before.
	row = _get_template_row(template_name)
	if row:
		if row.media_url and not media_url:
			media_url = row.media_url.strip().replace(" ", "%20")
			media_filename = media_filename or row.media_filename
		if row.send_first_name and not variables:
			variables = [_first_name(reference_doctype, reference_name)]
			params_fallback_value = params_fallback_value or {"FirstName": "user"}

	return send_template_message(
		to=to,
		template_name=template_name,
		variables=variables or [],
		reference_doctype=reference_doctype,
		reference_name=reference_name,
		media_url=media_url,
		media_filename=media_filename,
		source=source,
		buttons=buttons,
		attributes=attributes,
		params_fallback_value=params_fallback_value,
		# Manual send from the WhatsApp tab — attribute it to the logged-in
		# user so history shows who actually triggered it (vs. automated).
		triggered_by=frappe.session.user,
	)

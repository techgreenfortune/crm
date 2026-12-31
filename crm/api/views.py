import frappe
from pypika import Criterion


@frappe.whitelist()
def get_views(doctype: str):
	View = frappe.qb.DocType("CRM View Settings")
	query = (
		frappe.qb.from_(View)
		.select("*")
		.where(Criterion.any([View.user == "", View.user == frappe.session.user]))
	)
	if doctype:
		query = query.where(View.dt == doctype)
	views = query.run(as_dict=True)
	return _drop_duplicate_standard_views(views)


def _drop_duplicate_standard_views(views: list) -> list:
	# The frontend keeps the last standard view per list and view type; with duplicate rows
	# that could be a stale one while saves update another. Keep only the newest, the row
	# create_or_update_standard_view writes to.
	newest = {}
	for view in views:
		if view.is_standard and view.user:
			key = (view.dt, view.type)
			current = newest.get(key)
			if not current or (view.modified, view.creation) > (current.modified, current.creation):
				newest[key] = view
	return [
		view
		for view in views
		if not (view.is_standard and view.user) or newest.get((view.dt, view.type)) is view
	]

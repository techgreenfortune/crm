# Copyright (c) 2023, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import json

import frappe
from frappe.tests.utils import FrappeTestCase

from crm.api.views import get_views
from crm.fcrm.doctype.crm_view_settings.crm_view_settings import create_or_update_standard_view

KEY = {"dt": "CRM Lead", "type": "list", "is_standard": 1, "user": "Administrator"}


def _standard_row(filters: dict, modified: str) -> str:
	doc = frappe.get_doc(
		{
			"doctype": "CRM View Settings",
			"label": "List",
			"dt": "CRM Lead",
			"type": "list",
			"user": "Administrator",
			"is_standard": 1,
			"filters": json.dumps(filters),
		}
	).insert(ignore_permissions=True)
	frappe.db.set_value("CRM View Settings", doc.name, "modified", modified, update_modified=False)
	return doc.name


class TestCRMViewSettings(FrappeTestCase):
	"""Duplicate standard views (two racing first-time saves each inserting a row) made the
	list read one row while saves wrote another, so filters vanished on every list reload."""

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		for name in frappe.get_all("CRM View Settings", filters=KEY, pluck="name"):
			frappe.delete_doc("CRM View Settings", name, ignore_permissions=True, force=True)

	def tearDown(self):
		frappe.db.rollback()
		super().tearDown()

	def test_save_updates_newest_row_and_deletes_older_duplicates(self):
		_standard_row({}, "2026-11-01 10:00:00")
		newest = _standard_row({"status": "C0"}, "2026-11-02 10:00:00")

		create_or_update_standard_view(
			{
				"doctype": "CRM Lead",
				"type": "list",
				"label": "List",
				"filters": json.dumps({"status": "C0", "lead_status": "Active"}),
			}
		)

		rows = frappe.get_all("CRM View Settings", filters=KEY, fields=["name", "filters"])
		self.assertEqual([r.name for r in rows], [newest])
		self.assertEqual(json.loads(rows[0].filters), {"status": "C0", "lead_status": "Active"})

	def test_get_views_returns_only_the_newest_standard_view(self):
		_standard_row({}, "2026-11-01 10:00:00")
		newest = _standard_row({"status": "C0"}, "2026-11-02 10:00:00")

		standard = [v for v in get_views("CRM Lead") if v.is_standard and v.type == "list"]

		self.assertEqual([v.name for v in standard], [newest])

	def test_reading_and_saving_use_the_same_row(self):
		_standard_row({"status": "C0"}, "2026-11-02 10:00:00")
		_standard_row({}, "2026-11-01 10:00:00")

		create_or_update_standard_view(
			{"doctype": "CRM Lead", "type": "list", "label": "List", "filters": json.dumps({"status": "C1"})}
		)
		standard = [v for v in get_views("CRM Lead") if v.is_standard and v.type == "list"]

		self.assertEqual(len(standard), 1)
		self.assertEqual(json.loads(standard[0].filters), {"status": "C1"})

	def test_custom_views_are_not_deduplicated(self):
		names = [
			frappe.get_doc(
				{
					"doctype": "CRM View Settings",
					"label": label,
					"dt": "CRM Lead",
					"type": "list",
					"user": "Administrator",
					"is_standard": 0,
				}
			)
			.insert(ignore_permissions=True)
			.name
			for label in ("Mine A", "Mine B")
		]

		returned = {v.name for v in get_views("CRM Lead")}

		self.assertTrue(set(names) <= returned)

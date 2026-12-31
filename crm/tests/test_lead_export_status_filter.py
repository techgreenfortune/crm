import io

import frappe
from frappe.tests.utils import FrappeTestCase
from openpyxl import load_workbook

from crm.api.dashboard import download_lead_export
from crm.tests.factories import make_lead


class TestLeadExportStatusFilter(FrappeTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		super().tearDown()

	def _lead_at(self, phone, status):
		lead = make_lead(phone=phone, first_name=phone[-3:])
		frappe.db.set_value("CRM Lead", lead.name, "status", status, update_modified=False)
		return lead.name

	def _won(self, phone, created, stamp=None, log_date=None):
		name = self._lead_at(phone, "C4")
		frappe.db.set_value(
			"CRM Lead", name, {"creation": created, "custom_c4_entered_on": stamp}, update_modified=False
		)
		if log_date:
			frappe.get_doc(
				{
					"doctype": "CRM Status Change Log",
					"parenttype": "CRM Lead",
					"parentfield": "status_change_log",
					"parent": name,
					"from": "C4",
					"from_date": log_date,
				}
			).db_insert()
		return name

	def _export(self, **kwargs):
		frappe.response.pop("filecontent", None)
		download_lead_export(**kwargs)
		rows = list(
			load_workbook(io.BytesIO(frappe.response["filecontent"])).active.iter_rows(values_only=True)
		)
		header = rows[0]
		return {r[header.index("Lead ID")]: r[header.index("Stage")] for r in rows[1:]}

	def _scenario(self):
		return (
			self._lead_at("+919800000971", "C4"),
			self._lead_at("+919800000972", "C6"),
			self._lead_at("+919800000973", "C2"),
		)

	def test_single_status_keeps_only_that_stage(self):
		won, lost, active = self._scenario()

		rows = self._export(status="C4")

		self.assertIn(won, rows)
		self.assertNotIn(lost, rows)
		self.assertNotIn(active, rows)
		self.assertEqual(set(rows.values()), {"C4"})
		self.assertTrue(frappe.response["filename"].startswith("lead_export_C4_all_"))

	def test_json_list_of_statuses(self):
		won, lost, active = self._scenario()

		rows = self._export(status='["C4", "C6"]')

		self.assertIn(won, rows)
		self.assertIn(lost, rows)
		self.assertNotIn(active, rows)

	def test_c4_date_range_uses_won_date_not_creation(self):
		stamped = self._won("+919800000981", "2026-01-05 10:00:00", stamp="2026-03-10 10:00:00")
		logged = self._won("+919800000982", "2026-01-06 10:00:00", log_date="2026-03-12 09:00:00")
		won_earlier = self._won("+919800000983", "2026-03-02 10:00:00", stamp="2026-02-20 10:00:00")

		frappe.response.pop("filecontent", None)
		download_lead_export(status="C4", from_date="2026-03-01", to_date="2026-03-31")
		sheet = load_workbook(io.BytesIO(frappe.response["filecontent"])).active
		header, *data = list(sheet.iter_rows(values_only=True))
		won_on = {r[header.index("Lead ID")]: r[header.index("Stage Entered On")] for r in data}

		self.assertIn(stamped, won_on)
		self.assertIn(logged, won_on)
		self.assertNotIn(won_earlier, won_on)
		self.assertEqual(str(won_on[logged])[:10], "2026-03-12")

	def test_all_stages_range_still_uses_creation(self):
		won_in_march = self._won("+919800000984", "2026-01-05 10:00:00", stamp="2026-03-10 10:00:00")

		rows = self._export(from_date="2026-03-01", to_date="2026-03-31")

		self.assertNotIn(won_in_march, rows)

	def test_no_status_exports_every_stage(self):
		won, lost, active = self._scenario()

		rows = self._export()

		self.assertTrue({won, lost, active} <= rows.keys())
		self.assertTrue(frappe.response["filename"].startswith("lead_export_all_"))

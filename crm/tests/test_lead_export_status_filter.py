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

	def _export(self, **kwargs):
		frappe.response.pop("filecontent", None)
		download_lead_export(**kwargs)
		rows = list(load_workbook(io.BytesIO(frappe.response["filecontent"])).active.iter_rows(values_only=True))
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

	def test_no_status_exports_every_stage(self):
		won, lost, active = self._scenario()

		rows = self._export()

		self.assertTrue({won, lost, active} <= rows.keys())
		self.assertTrue(frappe.response["filename"].startswith("lead_export_all_"))

import json

import frappe
from frappe.tests.utils import FrappeTestCase

from crm.api.sales_mis import MAX_LEADS_PER_CALL, get_mis_lead_fields
from crm.tests.factories import make_lead, make_user


class TestSalesMisLeadFields(FrappeTestCase):
	def setUp(self):
		self.owner = make_user(
			email="mis-owner@example.com", full_name="Arjun Mis", roles=["Sales Executive"]
		)
		self.reader = make_user(email="mis-reader@example.com", roles=["Management"])
		frappe.set_user(self.reader.name)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		super().tearDown()

	def _lead(self, phone, **values):
		lead = make_lead(phone=phone)
		if values:
			frappe.db.set_value("CRM Lead", lead.name, values, update_modified=False)
		return lead.name

	def _deal(self, lead, closure, creation):
		deal = frappe.get_doc(
			{
				"doctype": "CRM Deal",
				"lead": lead,
				"expected_closure_date": closure,
				"deal_owner": "Administrator",
			}
		).insert(ignore_permissions=True, ignore_mandatory=True)
		frappe.db.set_value("CRM Deal", deal.name, "creation", creation, update_modified=False)

	def test_returns_mis_columns_per_lead(self):
		lead = self._lead(
			"+919800007101",
			lead_owner=self.owner.name,
			custom_final_margin=18.5,
		)
		self._deal(lead, "2026-12-15", "2026-10-01 10:00:00")
		self._deal(lead, "2027-01-20", "2026-11-01 10:00:00")

		[row] = get_mis_lead_fields([lead])

		self.assertEqual(row["lead"], lead)
		self.assertEqual(row["final_margin"], 18.5)
		self.assertEqual(row["sales_executive"], "Arjun Mis")
		self.assertEqual(row["sales_executive_email"], self.owner.name)
		self.assertEqual(row["expected_closure_date"], "2027-01-20")
		self.assertTrue(row["lead_date"])

	def test_lead_without_owner_or_deal_returns_nulls(self):
		lead = self._lead("+919800007102")

		[row] = get_mis_lead_fields([lead])

		self.assertIsNone(row["sales_executive"])
		self.assertIsNone(row["expected_closure_date"])

	def test_accepts_json_string_skips_unknown_and_dedupes(self):
		lead = self._lead("+919800007103")

		rows = get_mis_lead_fields(json.dumps([lead, lead, "CRM-LEAD-DOES-NOT-EXIST"]))

		self.assertEqual([r["lead"] for r in rows], [lead])

	def test_empty_list_returns_empty(self):
		self.assertEqual(get_mis_lead_fields([]), [])

	def test_rejects_malformed_input(self):
		for bad in ("not json", json.dumps({"lead": "x"}), [1, 2]):
			with self.assertRaises(frappe.ValidationError):
				get_mis_lead_fields(bad)

	def test_rejects_too_many_leads(self):
		with self.assertRaises(frappe.ValidationError):
			get_mis_lead_fields([f"L-{i}" for i in range(MAX_LEADS_PER_CALL + 1)])

	def test_requires_an_org_wide_role(self):
		frappe.set_user(self.owner.name)
		with self.assertRaises(frappe.PermissionError):
			get_mis_lead_fields([])

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from crm.tests.factories import make_lead


class TestRequestQuoteRequiresMapLink(FrappeTestCase):
	def setUp(self):
		super().setUp()
		self._patches = [
			patch("frappe.enqueue"),
			patch("frappe.utils.safe_exec.safe_enqueue"),
		]
		for p in self._patches:
			p.start()

	def tearDown(self):
		for p in self._patches:
			p.stop()
		frappe.db.rollback()
		super().tearDown()

	def test_blocks_new_request_without_map_link(self):
		from crm.api.quotes import request_quote

		lead = make_lead(phone="+919874100001")
		with self.assertRaises(frappe.MandatoryError):
			request_quote(lead.name)
		self.assertFalse(frappe.db.exists("CRM Quote Request", {"lead": lead.name}))

	def test_creates_request_with_map_link(self):
		from crm.api.quotes import request_quote

		lead = make_lead(phone="+919874100002", custom_google_map_link="https://maps.app.goo.gl/abc")
		qr_name = request_quote(lead.name)
		self.assertEqual(frappe.db.get_value("CRM Quote Request", qr_name, "lead"), lead.name)

	def test_returns_open_request_without_map_link(self):
		from crm.api.quotes import request_quote

		lead = make_lead(phone="+919874100003")
		qr = frappe.new_doc("CRM Quote Request")
		qr.update({"lead": lead.name, "status": "Pending"})
		qr.flags.ignore_mandatory = True
		qr.insert(ignore_permissions=True)

		self.assertEqual(request_quote(lead.name), qr.name)

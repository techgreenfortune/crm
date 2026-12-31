import io

import frappe
from frappe.tests.utils import FrappeTestCase
from openpyxl import load_workbook

from crm.api.dashboard import download_lead_export
from crm.tests.factories import make_lead, make_user

CALLER = "qual-caller@example.com"
OTHER_CALLER = "qual-caller2@example.com"
MARKETER = "qual-marketing@example.com"
SE1 = "qual-se1@example.com"
SE2 = "qual-se2@example.com"


class TestLeadQualificationExport(FrappeTestCase):
	def setUp(self):
		super().setUp()
		make_user(email=CALLER, roles=["Calling Team"], full_name="Cara Caller")
		make_user(email=OTHER_CALLER, roles=["Calling Team"], full_name="Otto Caller")
		make_user(email=MARKETER, roles=["Marketing"], full_name="Mia Marketing")
		make_user(email=SE1, roles=["Sales Executive"], full_name="Sam Sales")
		make_user(email=SE2, roles=["Sales Executive"], full_name="Sue Sales")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		super().tearDown()

	def _assign(self, lead, actor, owner):
		frappe.set_user(actor)
		doc = frappe.get_doc("CRM Lead", lead)
		doc.lead_owner = owner
		doc.save(ignore_permissions=True, ignore_version=False)
		frappe.set_user("Administrator")

	def _export(self):
		frappe.response.pop("filecontent", None)
		download_lead_export()
		header, *data = load_workbook(io.BytesIO(frappe.response["filecontent"])).active.iter_rows(
			values_only=True
		)
		cols = ("Qualification", "Caller", "Sales Person", "Qualification Timestamp")
		return {r[header.index("Lead ID")]: tuple(r[header.index(c)] for c in cols) for r in data}

	def test_caller_handoff_to_sales_person_is_qualification(self):
		lead = make_lead(phone="+919800000761").name
		self._assign(lead, CALLER, SE1)

		qualified, caller, sales_person, at = self._export()[lead]

		self.assertEqual((qualified, caller, sales_person), ("Y", "Cara Caller", "Sam Sales"))
		self.assertIsNotNone(at)

	def test_first_qualification_wins(self):
		lead = make_lead(phone="+919800000762").name
		self._assign(lead, CALLER, SE1)
		self._assign(lead, OTHER_CALLER, SE2)

		self.assertEqual(self._export()[lead][1:3], ("Cara Caller", "Sam Sales"))

	def test_non_caller_or_non_sales_handoff_is_not_qualification(self):
		by_marketing = make_lead(phone="+919800000763").name
		self._assign(by_marketing, MARKETER, SE1)
		to_caller = make_lead(phone="+919800000764").name
		self._assign(to_caller, CALLER, OTHER_CALLER)

		rows = self._export()

		self.assertEqual(rows[by_marketing], ("N", None, None, None))
		self.assertEqual(rows[to_caller], ("N", None, None, None))

	def test_caller_creating_lead_with_sales_owner_qualifies_at_creation(self):
		frappe.set_user(CALLER)
		lead = make_lead(phone="+919800000765", lead_owner=SE1)
		frappe.set_user("Administrator")
		self._assign(lead.name, MARKETER, SE2)

		qualified, caller, sales_person, at = self._export()[lead.name]

		self.assertEqual((qualified, caller, sales_person), ("Y", "Cara Caller", "Sam Sales"))
		self.assertEqual(str(at)[:19], str(lead.creation)[:19])

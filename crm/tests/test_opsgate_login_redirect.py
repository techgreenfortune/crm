from types import SimpleNamespace

import frappe
from frappe.tests.utils import FrappeTestCase
from werkzeug.exceptions import HTTPException

from crm.api.settings import redirect_login_to_opsgate

OPSGATE_URL = "https://opsgate.example.com"


class TestOpsGateLoginRedirect(FrappeTestCase):
	def setUp(self):
		frappe.db.set_single_value("FCRM Settings", "opsgate_login_redirect", 1)
		frappe.db.set_single_value("FCRM Settings", "opsgate_url", OPSGATE_URL)
		self._request = getattr(frappe.local, "request", None)
		frappe.set_user("Guest")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.local.request = self._request

	def _hit(self, path):
		frappe.local.request = SimpleNamespace(path=path)
		redirect_login_to_opsgate()

	def test_guest_redirect_is_temporary_and_uncacheable(self):
		with self.assertRaises(HTTPException) as ctx:
			self._hit("/crm")

		response = ctx.exception.get_response()
		self.assertEqual(response.status_code, 302)
		self.assertEqual(response.headers["Location"], OPSGATE_URL)
		self.assertEqual(response.headers["Cache-Control"], "no-store")

	def test_logged_in_user_is_not_redirected(self):
		frappe.set_user("Administrator")
		self._hit("/crm")

	def test_unrelated_path_is_not_redirected(self):
		self._hit("/api/method/frappe.www.login.login_via_key")

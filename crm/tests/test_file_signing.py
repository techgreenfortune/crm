from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from crm.api.files import _sign


class TestFileSigning(FrappeTestCase):
	def test_signature_does_not_depend_on_sso_secret(self):
		with patch.dict(frappe.local.conf, {"file_signing_secret": "signing", "crm_sso_secret": "sso"}):
			signature = _sign("file-1", 1)
		with patch.dict(frappe.local.conf, {"file_signing_secret": "signing", "crm_sso_secret": None}):
			self.assertEqual(_sign("file-1", 1), signature)
		with patch.dict(frappe.local.conf, {"file_signing_secret": "other", "crm_sso_secret": "sso"}):
			self.assertNotEqual(_sign("file-1", 1), signature)

	def test_missing_signing_secret_is_rejected(self):
		with patch.dict(frappe.local.conf, {"file_signing_secret": None, "crm_sso_secret": "sso"}):
			with self.assertRaises(frappe.AuthenticationError):
				_sign("file-1", 1)

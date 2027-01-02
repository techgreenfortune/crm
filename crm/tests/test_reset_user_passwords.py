import csv
import os
import stat
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.auth import LoginManager
from frappe.tests.utils import FrappeTestCase
from frappe.utils.password import check_password, update_password

from crm.scripts import reset_user_passwords as script

USERS = ["pwreset-a@example.com", "pwreset-b@example.com"]
OLD_PASSWORD = "old-Password-1"


class TestResetUserPasswords(FrappeTestCase):
	def setUp(self):
		tmp = tempfile.TemporaryDirectory()
		self.addCleanup(tmp.cleanup)
		self.path = os.path.join(tmp.name, "passwords.csv")
		for target in (
			patch.object(script, "_output_path", return_value=self.path),
			patch.object(frappe.db, "commit"),
			patch("builtins.print"),
		):
			target.start()
			self.addCleanup(target.stop)

		self.addCleanup(frappe.db.rollback)
		frappe.db.set_single_value("System Settings", "disable_user_pass_login", 0)
		frappe.db.set_single_value("System Settings", "force_user_to_reset_password", 0)
		for email in USERS:
			frappe.get_doc(
				doctype="User",
				user_type="System User",
				email=email,
				first_name="Reset",
				send_welcome_email=0,
				roles=[{"role": "Sales User"}],
			).insert(ignore_permissions=True)
			update_password(email, OLD_PASSWORD)

	def _passwords(self):
		with open(self.path, newline="") as f:
			return dict(csv.reader(f))

	def _must_change(self, user):
		return bool(LoginManager.force_user_to_reset_password(SimpleNamespace(user=user)))

	def test_dry_run_changes_nothing(self):
		script.run(only=USERS)

		self.assertFalse(os.path.exists(self.path))
		self.assertEqual(check_password(USERS[0], OLD_PASSWORD), USERS[0])
		self.assertFalse(self._must_change(USERS[0]))

	def test_reset_issues_unique_passwords_that_must_be_changed(self):
		script.run(dry_run=0, only=USERS)

		passwords = self._passwords()
		self.assertEqual(set(passwords), set(USERS))
		self.assertEqual(len(set(passwords.values())), len(USERS))
		self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
		for user, password in passwords.items():
			self.assertEqual(check_password(user, password), user)
			self.assertTrue(self._must_change(user))
			with self.assertRaises(frappe.AuthenticationError):
				check_password(user, OLD_PASSWORD)

	def test_rerun_skips_users_already_reset(self):
		script.run(dry_run=0, only=USERS[:1])
		first = self._passwords()[USERS[0]]

		script.run(dry_run=0, only=USERS)

		self.assertEqual(set(self._passwords()), set(USERS))
		self.assertEqual(self._passwords()[USERS[0]], first)

	def test_standard_disabled_and_excluded_users_are_skipped(self):
		frappe.db.set_value("User", USERS[0], "enabled", 0)

		names = {u.name for u in script._eligible_users(exclude=[USERS[1]])}

		self.assertFalse(names & {"Administrator", "Guest", *USERS})

	def test_failed_user_is_left_out_of_the_file(self):
		def fail_first(user, *args, **kwargs):
			if user == USERS[0]:
				raise RuntimeError("boom")

		with (
			patch.object(script, "update_password", side_effect=fail_first),
			patch.object(frappe.db, "rollback"),
			patch.object(frappe, "log_error") as log_error,
		):
			script.run(dry_run=0, only=USERS)

		self.assertEqual(set(self._passwords()), {USERS[1]})
		log_error.assert_called_once()

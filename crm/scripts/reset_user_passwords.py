"""
Give every CRM user a temporary password that must be changed at first login.

Run order:
    1. bench --site <site> execute crm.scripts.reset_user_passwords.run
       (dry run: lists who would be reset, changes nothing)
    2. bench --site <site> execute crm.scripts.reset_user_passwords.run --kwargs '{"dry_run": 0}'
    3. Share each password privately, then delete the output file.

Optional kwargs: "exclude" and "only", both lists of user emails.

Re-running resumes: users already in the output file are skipped. Once that file
is deleted, a full run resets everyone again, including users who have since
chosen their own password. Use "only" for individual users after that.
"""

import csv
import os
import secrets

import frappe
from frappe.utils import cint
from frappe.utils.password import update_password

OUTPUT_FILE = "crm_temporary_passwords.csv"
EXPIRED_RESET_DATE = "2000-01-01"
FORCE_RESET_AFTER_DAYS = 3650
PASSWORD_LENGTH = 14
# No 0/O, 1/l/I: people will retype these.
PASSWORD_ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def run(dry_run=1, exclude=None, only=None):
	if frappe.db.get_single_value("System Settings", "disable_user_pass_login"):
		frappe.throw("Password login is disabled in System Settings. Enable it before resetting passwords.")

	path = _output_path()
	done = _users_in_file(path)
	targets = [u for u in _eligible_users(exclude, only) if u.name not in done]

	for user in targets:
		print(f"{user.name}{'  [has API key: service account?]' if user.api_key else ''}")
	print(f"\n{len(targets)} to reset, {len(done)} already in {path}")
	_print_website_users()

	if cint(dry_run):
		print("Dry run: nothing changed.")
		return

	_enable_forced_reset()
	failed = [user.name for user in targets if not _reset(user.name, path)]

	print(f"Reset {len(targets) - len(failed)} users. Passwords are in {os.path.abspath(path)}")
	if failed:
		print(f"Failed (see Error Log, then re-run): {', '.join(failed)}")


def _output_path():
	return frappe.get_site_path("private", OUTPUT_FILE)


def _eligible_users(exclude=None, only=None):
	users = frappe.get_all(
		"User",
		filters={"enabled": 1, "user_type": "System User", "name": ["not in", frappe.STANDARD_USERS]},
		fields=["name", "api_key"],
		order_by="name asc",
	)
	excluded = set(exclude or [])
	users = [u for u in users if u.name not in excluded]
	if only is None:
		return users

	unknown = set(only) - {u.name for u in users}
	if unknown:
		frappe.throw(f"Not an enabled CRM user: {', '.join(sorted(unknown))}")
	return [u for u in users if u.name in only]


def _print_website_users():
	count = frappe.db.count(
		"User", {"enabled": 1, "user_type": "Website User", "name": ["not in", frappe.STANDARD_USERS]}
	)
	if count:
		print(f"{count} enabled Website Users are not included.")


def _users_in_file(path):
	if not os.path.exists(path):
		return set()
	with open(path, newline="") as f:
		return {row[0] for row in csv.reader(f) if row}


def _enable_forced_reset():
	if not cint(frappe.db.get_single_value("System Settings", "force_user_to_reset_password")):
		frappe.db.set_single_value("System Settings", "force_user_to_reset_password", FORCE_RESET_AFTER_DAYS)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit


def _reset(user, path):
	password = "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(PASSWORD_LENGTH))
	try:
		# Date first: logging sessions out commits, and a temporary password
		# must never be live without the forced change.
		frappe.db.set_value("User", user, "last_password_reset_date", EXPIRED_RESET_DATE)
		update_password(user, password, logout_all_sessions=True)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title=f"CRM password reset failed: {user}")
		frappe.db.commit()  # nosemgrep: frappe-manual-commit
		return False

	# Written after the commit, so a crash in between leaves the user out of the
	# file and the next run resets them again.
	_append(path, user, password)
	return True


def _append(path, user, password):
	fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
	with os.fdopen(fd, "a", newline="") as f:
		csv.writer(f).writerow([user, password])

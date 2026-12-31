"""check_app_permission gates the post-login landing redirect (/crm vs /app).

A System User lands on the CRM SPA only when CRM is their single app on the
apps screen, which requires crm.api.check_app_permission to return True. That
gate must pass for EVERY CRM role — regression: "Spotter" was missing from the
old hardcoded allowed_roles literal, so Spotter-only users landed on Desk.

These tests pin the role coverage to ROLE_RANK (the single source of truth in
role_config) so the set can never drift again.
"""

from __future__ import annotations

import frappe
from frappe.tests.utils import FrappeTestCase

from crm.api import check_app_permission
from crm.permissions.role_config import ROLE_RANK
from crm.tests.factories import make_user


class TestAppLandingRoles(FrappeTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")

	def test_spotter_only_user_passes_gate(self):
		"""Regression: Spotter was absent from allowed_roles → landed on /app."""
		user = make_user(email="spotter-landing@test.local", roles=["Spotter"])
		frappe.set_user(user.name)
		self.assertTrue(check_app_permission())

	def test_base_sales_user_passes_gate(self):
		"""Sales User is the base role bundled in lower-tier profiles."""
		user = make_user(email="salesuser-landing@test.local", roles=["Sales User"])
		frappe.set_user(user.name)
		self.assertTrue(check_app_permission())

	def test_every_crm_role_passes_gate(self):
		"""Drift guard: each role in ROLE_RANK lands on the CRM SPA."""
		for role in ROLE_RANK:
			with self.subTest(role=role):
				email = f"landing-{frappe.scrub(role)}@test.local"
				user = make_user(email=email, roles=[role])
				frappe.set_user(user.name)
				self.assertTrue(check_app_permission(), f"{role} should reach /crm")

	def test_non_crm_user_fails_gate(self):
		"""A user with no CRM role does not land on the CRM SPA."""
		user = make_user(email="outsider-landing@test.local", roles=["Blogger"])
		frappe.set_user(user.name)
		self.assertFalse(check_app_permission())

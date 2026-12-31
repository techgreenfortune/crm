# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import uuid

import frappe
from frappe.tests.utils import FrappeTestCase as IntegrationTestCase
from frappe.utils.nestedset import rebuild_tree

from crm.overrides.crm_lead_permissions import (
	allowed_assignees,
	bust_downstream_users_cache,
)
from crm.tests.factories import make_lead


class TestLeadAssignmentScope(IntegrationTestCase):
	"""Tree-scoped lead reassignment guard (ASM/RSM).

	Hierarchy used (mirrors the real org shape: Sales Head → RSM → ASM → SE):

	    head@scope.test              (root, Sales Head — tier-1 bypass)
	    ├── rsm-north@scope.test     (RSM)
	    │   ├── asm-a@scope.test     (ASM)
	    │   │   ├── se-1@scope.test  (SE)
	    │   │   └── se-2@scope.test  (SE)
	    │   └── asm-b@scope.test     (ASM, sibling of asm-a)
	    │       └── se-3@scope.test  (SE)
	    └── rsm-south@scope.test     (RSM, sibling of rsm-north)
	        └── se-4@scope.test      (SE)
	    orphan-asm@scope.test        (ASM with no hierarchy node)
	"""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_make_user("head@scope.test", roles=["Sales Head"])
		_make_user("rsm-north@scope.test", roles=["RSM"])
		_make_user("rsm-south@scope.test", roles=["RSM"])
		_make_user("asm-a@scope.test", roles=["ASM"])
		_make_user("asm-b@scope.test", roles=["ASM"])
		_make_user("se-1@scope.test", roles=["Sales Executive"])
		_make_user("se-2@scope.test", roles=["Sales Executive"])
		_make_user("se-3@scope.test", roles=["Sales Executive"])
		_make_user("se-4@scope.test", roles=["Sales Executive"])
		_make_user("orphan-asm@scope.test", roles=["ASM"])

		head = _make_node("head@scope.test", is_group=1)
		rsm_n = _make_node("rsm-north@scope.test", reports_to=head.name, is_group=1)
		rsm_s = _make_node("rsm-south@scope.test", reports_to=head.name, is_group=1)
		asm_a = _make_node("asm-a@scope.test", reports_to=rsm_n.name, is_group=1)
		asm_b = _make_node("asm-b@scope.test", reports_to=rsm_n.name, is_group=1)
		_make_node("se-1@scope.test", reports_to=asm_a.name)
		_make_node("se-2@scope.test", reports_to=asm_a.name)
		_make_node("se-3@scope.test", reports_to=asm_b.name)
		_make_node("se-4@scope.test", reports_to=rsm_s.name)

		rebuild_tree("CRM Sales Hierarchy")
		bust_downstream_users_cache()
		frappe.db.commit()  # FrappeTestCase rolls back per-test; commit so the
		# hierarchy survives across the suite. tearDownClass cleans up.

	@classmethod
	def tearDownClass(cls):
		for user in [
			"se-1@scope.test",
			"se-2@scope.test",
			"se-3@scope.test",
			"se-4@scope.test",
			"asm-a@scope.test",
			"asm-b@scope.test",
			"rsm-north@scope.test",
			"rsm-south@scope.test",
			"orphan-asm@scope.test",
			"head@scope.test",
		]:
			node = frappe.db.get_value("CRM Sales Hierarchy", {"user": user}, "name")
			if node:
				frappe.delete_doc("CRM Sales Hierarchy", node, force=True, ignore_permissions=True)
		bust_downstream_users_cache()
		frappe.db.commit()
		super().tearDownClass()

	# ------------------------------------------------------------------
	# allowed_assignees — pure helper
	# ------------------------------------------------------------------

	def test_asm_allowed_set_includes_downstream_and_direct_upline(self):
		allowed = allowed_assignees("asm-a@scope.test")
		self.assertIsNotNone(allowed)
		# Downstream: self + reports
		self.assertIn("asm-a@scope.test", allowed)
		self.assertIn("se-1@scope.test", allowed)
		self.assertIn("se-2@scope.test", allowed)
		# Direct upline (1 step) — escalation path
		self.assertIn("rsm-north@scope.test", allowed)
		# Two steps up — out of scope
		self.assertNotIn("head@scope.test", allowed)
		# Siblings and their reports — blocked
		self.assertNotIn("asm-b@scope.test", allowed)
		self.assertNotIn("se-3@scope.test", allowed)
		# Other-tree — blocked
		self.assertNotIn("rsm-south@scope.test", allowed)
		self.assertNotIn("se-4@scope.test", allowed)

	def test_rsm_allowed_set_is_full_subtree_plus_sales_head(self):
		# RSM gets their entire subtree (all ASMs + all SEs under them) plus
		# Sales Head as direct upline (escalation path).
		allowed = allowed_assignees("rsm-north@scope.test")
		self.assertIsNotNone(allowed)
		self.assertEqual(
			allowed,
			{
				"head@scope.test",
				"rsm-north@scope.test",
				"asm-a@scope.test",
				"asm-b@scope.test",
				"se-1@scope.test",
				"se-2@scope.test",
				"se-3@scope.test",
			},
		)

	def test_orphan_returns_none(self):
		self.assertIsNone(allowed_assignees("orphan-asm@scope.test"))

	# ------------------------------------------------------------------
	# CRMLead._check_write_permission — lead_owner reassignment guard
	# ------------------------------------------------------------------
	#
	# Multi-assignee (and the ToDo before_insert guard) was retired. Ownership
	# is a single ``lead_owner`` field, so the guard now fires on a lead_owner
	# change during save. An ASM/RSM may only hand a lead they own to their
	# downstream subtree or their direct manager (1 step up).

	def _reassign(self, owner, actor, new_owner):
		"""Create a lead owned by ``owner``, then — acting as ``actor`` — set
		``lead_owner`` to ``new_owner`` and save. Propagates any save error.

		Fetches a fresh doc (not the make_lead object, which retains the
		ignore_permissions insert flag that would skip the write guard)."""
		name = make_lead(phone="+9199" + str(uuid.uuid4().int)[:8], lead_owner=owner).name
		original = frappe.session.user
		frappe.set_user(actor)
		try:
			doc = frappe.get_doc("CRM Lead", name)
			doc.lead_owner = new_owner
			doc.save()
		finally:
			frappe.set_user(original)

	def test_asm_can_reassign_own_lead_to_downstream_report(self):
		self._reassign("asm-a@scope.test", "asm-a@scope.test", "se-1@scope.test")  # no throw

	def test_asm_can_reassign_own_lead_to_direct_manager(self):
		# Direct upline (1 step) is the escalation path — allowed.
		self._reassign("asm-a@scope.test", "asm-a@scope.test", "rsm-north@scope.test")  # no throw

	def test_asm_cannot_reassign_two_steps_up(self):
		# Sales Head sits above RSM — out of ASM's reach.
		with self.assertRaises(frappe.PermissionError):
			self._reassign("asm-a@scope.test", "asm-a@scope.test", "head@scope.test")

	def test_asm_cannot_reassign_to_sibling(self):
		with self.assertRaises(frappe.PermissionError):
			self._reassign("asm-a@scope.test", "asm-a@scope.test", "asm-b@scope.test")

	def test_asm_cannot_reassign_into_other_tree(self):
		with self.assertRaises(frappe.PermissionError):
			self._reassign("asm-a@scope.test", "asm-a@scope.test", "se-4@scope.test")

	def test_rsm_can_reassign_across_their_full_subtree(self):
		for assignee in ("asm-a@scope.test", "se-1@scope.test", "se-3@scope.test"):
			self._reassign("rsm-north@scope.test", "rsm-north@scope.test", assignee)  # no throw

	def test_rsm_cannot_reassign_into_sibling_rsm_tree(self):
		with self.assertRaises(frappe.PermissionError):
			self._reassign("rsm-north@scope.test", "rsm-north@scope.test", "se-4@scope.test")

	def test_orphan_asm_can_reassign_own_lead_anywhere(self):
		# Orphan (no hierarchy node) owns the lead → owner early-return path;
		# the tree guard is skipped (allowed_assignees returns None).
		self._reassign("orphan-asm@scope.test", "orphan-asm@scope.test", "se-4@scope.test")  # no throw

	def test_sales_head_bypasses_reassign_guard(self):
		# Tier-1 keeps cross-team transfer rights.
		self._reassign("se-1@scope.test", "head@scope.test", "se-4@scope.test")  # no throw


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------


def _make_user(email, roles=None):
	if frappe.db.exists("User", email):
		u = frappe.get_doc("User", email)
	else:
		u = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": email.split("@")[0],
				"send_welcome_email": 0,
			}
		).insert(ignore_permissions=True)
	for role in roles or []:
		if not any(r.role == role for r in u.roles):
			u.add_roles(role)
	return u


def _make_node(user, reports_to=None, is_group=0):
	existing = frappe.db.get_value("CRM Sales Hierarchy", {"user": user}, "name")
	if existing:
		return frappe.get_doc("CRM Sales Hierarchy", existing)
	return frappe.get_doc(
		{
			"doctype": "CRM Sales Hierarchy",
			"user": user,
			"reports_to": reports_to,
			"is_group": is_group,
		}
	).insert(ignore_permissions=True)



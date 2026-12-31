"""Single source of truth for CRM role metadata.

Every role-aware piece of the system reads from this module:

- ``crm/api/session.py`` imports ``ROLE_PRIORITY`` to decide which role label
  to display when a user has multiple roles.
- ``crm/overrides/crm_lead_permissions.py`` imports ``TIER1_FULL_RW`` (full-RW
  bypass), ``FIELD_GATED_RW`` + ``OWNER_SCOPE_ROLES`` (the Management
  read-only write-override set), and ``STAGE_LOCKED`` / ``QUOTE_SCOPE_ROLES``
  (roles barred from creating leads). Lead *visibility* is pure-hierarchy
  (``downstream_users`` over CRM Sales Hierarchy), not matrix-driven — Calling
  Team additionally owns the ownerless new-lead inbox.
- The frontend (``frontend/src/stores/users.js``) fetches a JSON-serializable
  subset via :func:`get_hierarchy_role_config` to power ``isManager`` /
  ``isSalesUser`` and the Sales Hierarchy tree's ``canDrop`` rule.

Adding/renaming/re-ranking a CRM role is a one-file change here.

ROLE_RANK alignment with the access matrix: RSM is above ASM (per the docstring
in ``crm_lead_permissions.py``), SE/PSE are leaf-level, the tier-1 full-RW roles
sit at the top, and cross-cutting roles (Management, Marketing, Calling/B2F/
Estimation/JSE) sit at the leaf with no subordinates because the tree
isn't their permission gate.
"""

import frappe

# Reporting-tree rank. Lower = more senior. ``canDrop`` in the Hierarchy UI
# blocks moves where ``src.role_rank < tgt.role_rank`` (would put a more-senior
# user under a less-senior one). Same-rank parent-child is allowed by design.
ROLE_RANK: dict[str, int] = {
	"System Manager": 0,
	"Sales Head": 1,
	"Sales Coordinator": 1,
	"RSM": 2,
	"ASM": 3,
	"Dealer": 3,
	"Sales Executive": 4,
	"Project Sales Executive": 4,
	"Spotter": 4,
	"Jr. Sales Executive": 4,
	"Management": 4,
	"Marketing": 4,
	"Calling Team": 4,
	"B2F Team": 4,
	"Estimation Team": 4,
}

# Display priority for the User Resource. The most-prestigious role a user
# holds wins when assigning the displayed role. NOT the same as ROLE_RANK —
# ROLE_RANK is reporting-tree position; ROLE_PRIORITY is purely a UI display
# preference (e.g. Marketing comes before ASM here, even though Marketing is
# a leaf role in the hierarchy).
ROLE_PRIORITY: tuple[str, ...] = (
	"System Manager",
	"Sales Head",
	"Sales Coordinator",
	"Management",
	"Marketing",
	"ASM",
	"RSM",
	"Dealer",
	"Sales Executive",
	"Project Sales Executive",
	"Spotter",
	"Calling Team",
	"Jr. Sales Executive",
	"B2F Team",
	"Estimation Team",
)

# Access-matrix sets for the CRM Lead 14-role policy. See the docstring in
# ``crm/overrides/crm_lead_permissions.py`` for the full matrix.
# Tier-1 = full-visibility roles (empty permission-query filter, see every lead
# incl. ownerless). System Manager / Sales Head / Sales Coordinator are full
# read-write. Management is also here for VISIBILITY (promoted from the old
# "read-only across assigned leads" to "sees every lead" on 2026-06-01), but it
# stays READ-ONLY via its CRM Lead/Deal doctype permission (write=0) — the
# docperm, not this set, is what blocks Management writes.
TIER1_FULL_RW: frozenset[str] = frozenset({"System Manager", "Sales Head", "Sales Coordinator", "Management"})
FIELD_GATED_RW: frozenset[str] = frozenset({"Marketing", "B2F Team"})
STAGE_LOCKED: dict[str, frozenset[str]] = {
	"B2F Team": frozenset({"C7"}),
}

# Roles whose lead visibility is gated on an active CRM Quote Request rather
# than a fixed stage. "Active" = Pending / Quote Received / Revision Requested.
QUOTE_SCOPE_ROLES: frozenset[str] = frozenset({"Estimation Team"})

# Owner-scoped roles. ``scope`` is ``"self"`` (owner = user) or ``"downstream"``
# (owner in the user's CRM Sales Hierarchy subtree). ``lead_type`` restricts the
# rule to a specific ``custom_lead_type`` value or is ``None`` for any-type.
OWNER_SCOPE_ROLES: dict[str, dict] = {
	"Sales Executive": {"scope": "self", "lead_type": "Retail"},
	"Project Sales Executive": {"scope": "self", "lead_type": "Projects"},
	# Spotter — SE-peer with no lead-type lock: own/assigned leads of any type.
	"Spotter": {"scope": "self", "lead_type": None},
	# Jr. Sales Executive — own leads only (no broad pool access), any type.
	"Jr. Sales Executive": {"scope": "self", "lead_type": None},
	# Dealer — ASM-equivalent downstream visibility, any lead_type. Channel
	# identity comes from the role assignment, not custom_lead_type. The
	# OpsGate handoff layer detects dealer-owned leads via this role.
	"Dealer": {"scope": "downstream", "lead_type": None},
	"ASM": {"scope": "downstream", "lead_type": None},
	"RSM": {"scope": "downstream", "lead_type": None},
}

# Downstream-scoped roles — subject to the tree-scoped reassignment guard
# (``CRMLead._check_write_permission`` via ``allowed_assignees``) and used by
# ``crm.api.session._resolve_allowed_users`` to scope the owner picker. Derived
# from OWNER_SCOPE_ROLES so adding a new downstream role is a one-line change.
DOWNSTREAM_SCOPE_ROLES: frozenset[str] = frozenset(
	r for r, cfg in OWNER_SCOPE_ROLES.items() if cfg["scope"] == "downstream"
)

# Qualification (lead export): a QUALIFIER_ROLES user hands a lead to an owner holding a
# QUALIFICATION_SALES_ROLES role. Roles are read as of today, not as of the handoff.
QUALIFIER_ROLES: frozenset[str] = frozenset({"Calling Team"})
QUALIFICATION_SALES_ROLES: frozenset[str] = frozenset(OWNER_SCOPE_ROLES)

# Roles that have no assign-to rights — they receive staged leads or cost
# estimates but cannot initiate or change assignments.
ASSIGN_BLOCKED_ROLES: frozenset[str] = frozenset({"B2F Team", "Estimation Team"})

# Roles permitted to review a CRM Quote Request — see the status field and
# choose Accept / Revision Requested. Lead owner always gets review access;
# this set adds the managerial chain (tier-1 + hierarchy managers) so ASM/RSM
# can review quotes for their SEs' leads without being the lead_owner.
REVIEWER_ROLES: frozenset[str] = TIER1_FULL_RW | DOWNSTREAM_SCOPE_ROLES

# Managers (tier-1; ASM/RSM are not managers) allowed to move an Accepted quote back (e.g. to Quote Received) while the lead
# is not in a terminal stage. C4 (Won) and C6 (Lost) are terminal, so quotes there stay locked;
# C7 (Forwarded to Fabricator) is not — it still resolves to C4 or C6. Management is read-only.
QUOTE_REVERT_ROLES: frozenset[str] = TIER1_FULL_RW - {"Management"}
QUOTE_REVERT_LOCKED_STAGES: frozenset[str] = frozenset({"C4", "C6"})

# Roles that occupy non-leaf positions in CRM Sales Hierarchy: tier-1 sits at
# the root, downstream-scoped roles (RSM / ASM) sit in the middle with reports
# below them. Used by ``crm.api.user.update_user_role`` to block demoting a
# user with active hierarchy responsibility (root node or has direct reports)
# to a non-managerial profile. System Manager is in the set too but never
# reaches the gate — it's handled out-of-band in update_user_role. (Management
# is included via TIER1_FULL_RW.)
MANAGERIAL_ROLES: frozenset[str] = TIER1_FULL_RW | DOWNSTREAM_SCOPE_ROLES

# Roles that may download the C6 (Lost) export from the dashboard. Which rows they get is
# still decided by the dashboard hierarchy scope (crm.api.dashboard._scope_users).
C6_EXPORT_ROLES: frozenset[str] = MANAGERIAL_ROLES

# Roles that may set up and change any CRM Telephony Agent — the record that decides which phone
# Exotel rings for a user. Everyone else sees only their own record and may change only their own
# calling preferences (crm/permissions/telephony_agent.py). Management is read-only across the CRM, so
# it is left out here too — otherwise the settings page would offer it fields it can't save.
TELEPHONY_AGENT_MANAGER_ROLES: frozenset[str] = TIER1_FULL_RW - {"Management"}

# Roles no Restricted Field rule can hide fields from (crm/permissions/field_visibility.py).
# Estimation Team fills the restricted quote fields, so hiding them would break its own form.
RESTRICTED_FIELD_EXEMPT_ROLES: frozenset[str] = frozenset({"System Manager", "Estimation Team"})


@frappe.whitelist()
def get_hierarchy_role_config() -> dict:
	"""Returns the role metadata the frontend needs.

	``tier1_full_rw`` is the sorted list form so the JSON payload is stable.
	Other access-matrix sets (``STAGE_LOCKED`` / ``OWNER_SCOPE_ROLES`` / etc.)
	stay backend-only — the frontend doesn't make policy decisions, it just
	gates UI elements on tier-1 membership and reads ``ROLE_RANK`` for the
	Sales Hierarchy tree.
	"""
	# Gate: matches the pattern in crm/api/session.py — non-CRM users (and
	# Guest) get a PermissionError instead of a peek at the role topology.
	from crm.api.session import get_session_role_flags

	get_session_role_flags()
	return {
		"role_rank": ROLE_RANK,
		"tier1_full_rw": sorted(TIER1_FULL_RW),
		"reviewer_roles": sorted(REVIEWER_ROLES),
		"telephony_agent_manager_roles": sorted(TELEPHONY_AGENT_MANAGER_ROLES),
		"c6_export_roles": sorted(C6_EXPORT_ROLES),
	}

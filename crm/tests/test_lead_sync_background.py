# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

"""sync_leads_from_all_enabled_sources scheduler dispatch: only enabled
sources matching the requested frequency run, and one source's failure
must not stop the rest of the batch."""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from crm.lead_syncing.background_sync import sync_leads_from_all_enabled_sources


class TestSyncLeadsFromAllEnabledSources(FrappeTestCase):
	def setUp(self):
		super().setUp()
		self._fb_fetch_patch = patch(
			"crm.lead_syncing.doctype.lead_sync_source.lead_sync_source.fetch_and_store_pages_from_facebook"
		)
		self._fb_fetch_patch.start()

	def tearDown(self):
		self._fb_fetch_patch.stop()
		frappe.db.rollback()
		super().tearDown()

	def _make_source(self, name, enabled, frequency):
		return frappe.get_doc(
			{
				"doctype": "Lead Sync Source",
				"name": name,
				"type": "Facebook",
				"access_token": "dummy-token",
				"enabled": enabled,
				"background_sync_frequency": frequency,
			}
		).insert(ignore_permissions=True)

	def test_only_enabled_sources_matching_frequency_are_synced(self):
		self._make_source("Test BG Enabled Hourly", 1, "Hourly")
		self._make_source("Test BG Disabled Hourly", 0, "Hourly")
		self._make_source("Test BG Enabled Daily", 1, "Daily")

		with patch(
			"crm.lead_syncing.doctype.lead_sync_source.lead_sync_source.LeadSyncSource._sync_leads"
		) as mock_sync:
			sync_leads_from_all_enabled_sources("Hourly")

		self.assertEqual(mock_sync.call_count, 1)

	def test_one_source_failing_does_not_stop_the_rest(self):
		self._make_source("Test BG Failing", 1, "Hourly")
		self._make_source("Test BG Succeeding", 1, "Hourly")

		def side_effect(self):
			if self.name == "Test BG Failing":
				raise Exception("boom")

		with (
			patch(
				"crm.lead_syncing.doctype.lead_sync_source.lead_sync_source.LeadSyncSource._sync_leads",
				side_effect=side_effect,
				autospec=True,
			) as mock_sync,
			patch("frappe.log_error") as mock_log,
		):
			sync_leads_from_all_enabled_sources("Hourly")

		self.assertEqual(mock_sync.call_count, 2)
		mock_log.assert_called_once()

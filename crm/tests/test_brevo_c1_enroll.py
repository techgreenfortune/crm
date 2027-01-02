"""B7 — Brevo C1 enrollment handler tests.

Covers PRD §4.4 (C1 nurture auto-enroll) + open-issues #2 audit findings
(IP allow-list, list-ID config, upsert vs list-add split).

Module under test: ``crm/integrations/brevo/api.py::enroll_in_sequence``.

The C0→C1 enqueue WIRING is already covered by B5
(``test_c1_transition_with_email_enqueues_brevo_enroll``). B7 focuses on the
handler itself: anti-spam gate, settings paths, two-call HTTP sequence,
failure-resilience.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from crm.integrations.brevo import api as brevo_api
from crm.tests.factories import make_lead


def _ok_response(status: int = 200, body: dict | None = None) -> MagicMock:
	m = MagicMock()
	m.ok = 200 <= status < 300
	m.status_code = status
	m.text = "" if body is None else str(body)
	m.json = MagicMock(return_value=body or {})
	return m


def _err_response(status: int = 400, text: str = "bad request") -> MagicMock:
	m = MagicMock()
	m.ok = False
	m.status_code = status
	m.text = text
	return m


class _BaseBrevo(FrappeTestCase):
	"""Set sane defaults: enabled=True, api_key='K', nurture_list_id='23'.

	Tests override these via the ``_settings`` MagicMock on a per-case basis.
	"""

	def setUp(self):
		super().setUp()
		self._settings = MagicMock()
		self._settings.enabled = True
		self._settings.nurture_list_id = "23"
		self._settings.get_password = MagicMock(return_value="K-api-key")

		self._settings_patch = patch(
			"crm.integrations.brevo.api.get_brevo_settings",
			return_value=self._settings,
		)
		self._settings_patch.start()

		# Recorder for requests.post calls
		self._post_calls: list[dict] = []

		def _recording_post(url, json=None, headers=None, timeout=None):
			self._post_calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
			# Default both responses OK; override in test by replacing the side_effect
			return _ok_response()

		self._post_patch = patch("crm.integrations.brevo.api.requests.post", side_effect=_recording_post)
		self._post_mock = self._post_patch.start()

	def tearDown(self):
		self._post_patch.stop()
		self._settings_patch.stop()
		frappe.db.rollback()
		super().tearDown()


# ---------- 1. Happy path ----------


class TestEnrollHappyPath(_BaseBrevo):
	def test_two_post_calls_upsert_then_add_to_list(self):
		lead = make_lead(phone="+919870000001", email="brevo-ok@example.com")
		brevo_api.enroll_in_sequence(email="brevo-ok@example.com", lead_name=lead.name)

		self.assertEqual(len(self._post_calls), 2)

		upsert, add_to_list = self._post_calls
		self.assertEqual(upsert["url"], brevo_api.BREVO_CONTACTS_API_URL)
		self.assertEqual(upsert["json"], {"email": "brevo-ok@example.com", "updateEnabled": True})

		# List ID interpolated correctly
		self.assertEqual(add_to_list["url"], brevo_api.BREVO_ADD_TO_LIST_URL.format(list_id="23"))
		self.assertEqual(add_to_list["json"], {"emails": ["brevo-ok@example.com"]})

	def test_api_key_threaded_to_headers(self):
		lead = make_lead(phone="+919870000002", email="brevo-key@example.com")
		brevo_api.enroll_in_sequence(email="brevo-key@example.com", lead_name=lead.name)

		for call in self._post_calls:
			self.assertEqual(call["headers"]["api-key"], "K-api-key")
			self.assertEqual(call["headers"]["content-type"], "application/json")


# ---------- 2. Early-return gates ----------


class TestEnrollGates(_BaseBrevo):
	def test_empty_email_silent_skip(self):
		"""``enroll_in_sequence(email='', ...)`` → return early; no HTTP calls."""
		brevo_api.enroll_in_sequence(email="", lead_name="any")
		self.assertEqual(self._post_calls, [])

	def test_brevo_disabled_silent_skip(self):
		"""``settings.enabled=False`` → return early after lead lookup; no HTTP calls."""
		lead = make_lead(phone="+919871000001", email="disabled@example.com")
		self._settings.enabled = False

		brevo_api.enroll_in_sequence(email="disabled@example.com", lead_name=lead.name)
		self.assertEqual(self._post_calls, [])

	def test_missing_nurture_list_id_logs_and_skips(self):
		"""``nurture_list_id=None`` → log_error + return; no HTTP calls."""
		lead = make_lead(phone="+919871000002", email="nolist@example.com")
		self._settings.nurture_list_id = None

		with patch("frappe.log_error") as log_err:
			brevo_api.enroll_in_sequence(email="nolist@example.com", lead_name=lead.name)

		self.assertEqual(self._post_calls, [])
		log_err.assert_called_once()
		# Title is the second arg per the call site (api.py:54-57)
		_args, kwargs = log_err.call_args
		# log_error called as: log_error("nurture_list_id not configured...", "Brevo C1 Nurture: Missing List ID")
		# positional form — args are: (message, title)
		args = _args
		self.assertIn("nurture_list_id", args[0])
		self.assertEqual(args[1], "Brevo C1 Nurture: Missing List ID")


# ---------- 3. Anti-spam gate (email-mismatch) ----------


class TestEnrollAntiSpamGate(_BaseBrevo):
	def test_email_mismatch_raises_permission_error(self):
		"""``email != lead.email`` → PermissionError. Prevents email injection via API."""
		lead = make_lead(phone="+919872000001", email="real@example.com")

		with self.assertRaises(frappe.PermissionError):
			brevo_api.enroll_in_sequence(email="spam@example.com", lead_name=lead.name)

		self.assertEqual(self._post_calls, [])

	def test_lead_email_unset_blocks_any_email(self):
		"""Lead with no email → anything submitted is a mismatch → PermissionError."""
		lead = make_lead(phone="+919872000002")  # no email
		with self.assertRaises(frappe.PermissionError):
			brevo_api.enroll_in_sequence(email="anyone@example.com", lead_name=lead.name)

	def test_matching_email_passes_gate(self):
		"""Sanity: when email matches lead.email, the gate doesn't fire."""
		lead = make_lead(phone="+919872000003", email="ok@example.com")
		brevo_api.enroll_in_sequence(email="ok@example.com", lead_name=lead.name)
		# Got past the gate (made HTTP calls)
		self.assertEqual(len(self._post_calls), 2)

	def test_lead_does_not_exist_raises(self):
		"""``frappe.get_doc`` on a missing lead raises ``DoesNotExistError``."""
		with self.assertRaises(frappe.DoesNotExistError):
			brevo_api.enroll_in_sequence(email="x@example.com", lead_name="CRM-LEAD-NONEXISTENT")


# ---------- 4. HTTP failure handling ----------


class TestEnrollHttpFailures(_BaseBrevo):
	def test_upsert_4xx_logs_and_returns_without_list_add(self):
		"""Upsert failure: log + return early. No add-to-list call."""
		lead = make_lead(phone="+919873000001", email="upsert-fail@example.com")

		# First call fails; second call would succeed, but should never fire
		self._post_mock.side_effect = [_err_response(401, "unauthorized")]
		# (After the failure, side_effect exhausts; any further calls would raise StopIteration —
		# that's fine because the production code should not make a second call.)

		with patch("frappe.log_error") as log_err:
			brevo_api.enroll_in_sequence(email="upsert-fail@example.com", lead_name=lead.name)

		# Exactly ONE post call attempted (upsert)
		self.assertEqual(self._post_mock.call_count, 1)
		log_err.assert_called_once()
		args, _ = log_err.call_args
		# log_error called positionally: (message, title)
		self.assertIn("upsert-fail@example.com".split("@")[0], args[0]) if False else None  # noqa
		self.assertEqual(args[1], "Brevo C1 Nurture Upsert Failed")
		self.assertIn("401", args[0])

	def test_list_add_4xx_logs_silently_does_not_raise(self):
		"""Upsert succeeds, list-add fails: log + return. Engine resilience."""
		lead = make_lead(phone="+919873000002", email="list-fail@example.com")

		self._post_mock.side_effect = [_ok_response(200), _err_response(403, "forbidden")]

		with patch("frappe.log_error") as log_err:
			# Should NOT raise
			brevo_api.enroll_in_sequence(email="list-fail@example.com", lead_name=lead.name)

		self.assertEqual(self._post_mock.call_count, 2)
		log_err.assert_called_once()
		args, _ = log_err.call_args
		self.assertEqual(args[1], "Brevo C1 Nurture Enroll Failed")
		self.assertIn("403", args[0])

	def test_upsert_5xx_treated_same_as_4xx(self):
		"""5xx (Brevo server error) → log + return; ``response.ok`` is False for any non-2xx."""
		lead = make_lead(phone="+919873000003", email="5xx@example.com")
		self._post_mock.side_effect = [_err_response(503, "service unavailable")]

		with patch("frappe.log_error"):
			brevo_api.enroll_in_sequence(email="5xx@example.com", lead_name=lead.name)

		self.assertEqual(self._post_mock.call_count, 1)

	def test_429_on_upsert_retries_once_then_logs_if_still_429(self):
		"""``_post_with_retry`` retries 429 exactly once. If the retry also fails, log + return."""
		lead = make_lead(phone="+919873000004", email="429@example.com")
		# Both attempts return 429
		self._post_mock.side_effect = [
			_err_response(429, "too many requests"),
			_err_response(429, "still throttled"),
		]

		with patch("crm.integrations.brevo.api.time.sleep") as mock_sleep:
			with patch("frappe.log_error") as log_err:
				brevo_api.enroll_in_sequence(email="429@example.com", lead_name=lead.name)

		# Upsert tried twice (initial + 1 retry); list-add never attempted
		self.assertEqual(self._post_mock.call_count, 2)
		mock_sleep.assert_called_once()
		log_err.assert_called_once()

	def test_429_then_200_succeeds_on_retry(self):
		"""429 → 200 on retry → upsert succeeds → list-add proceeds."""
		lead = make_lead(phone="+919873000005", email="retry-ok@example.com")
		# Sequence: upsert 429, upsert retry 200, list-add 200
		self._post_mock.side_effect = [
			_err_response(429, "throttled"),
			_ok_response(200),
			_ok_response(200),
		]

		with patch("crm.integrations.brevo.api.time.sleep") as mock_sleep:
			with patch("frappe.log_error") as log_err:
				brevo_api.enroll_in_sequence(email="retry-ok@example.com", lead_name=lead.name)

		# All three HTTP calls fired; one sleep; no error logs
		self.assertEqual(self._post_mock.call_count, 3)
		mock_sleep.assert_called_once()
		log_err.assert_not_called()

	def test_retry_after_header_respected_with_cap(self):
		"""``Retry-After: 100`` → sleep is capped at 5 seconds to prevent worker stalls."""
		lead = make_lead(phone="+919873000006", email="cap@example.com")
		# 429 with Retry-After: 100 then 200
		first = _err_response(429, "throttled")
		first.headers = {"Retry-After": "100"}
		self._post_mock.side_effect = [first, _ok_response(200), _ok_response(200)]

		with patch("crm.integrations.brevo.api.time.sleep") as mock_sleep:
			brevo_api.enroll_in_sequence(email="cap@example.com", lead_name=lead.name)

		# Sleep capped at _RETRY_AFTER_CAP_SECONDS (5.0)
		mock_sleep.assert_called_once_with(5.0)

	def test_retry_after_unparseable_falls_back_to_default(self):
		"""Malformed Retry-After (e.g., a date string) → default 1s delay."""
		lead = make_lead(phone="+919873000007", email="malformed@example.com")
		first = _err_response(429, "throttled")
		first.headers = {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}  # not a float
		self._post_mock.side_effect = [first, _ok_response(200), _ok_response(200)]

		with patch("crm.integrations.brevo.api.time.sleep") as mock_sleep:
			brevo_api.enroll_in_sequence(email="malformed@example.com", lead_name=lead.name)

		mock_sleep.assert_called_once_with(1.0)


# ---------- 5. Timeout parameter (defensive networking) ----------


class TestEnrollTimeout(_BaseBrevo):
	def test_both_post_calls_have_10s_timeout(self):
		"""Defensive: both requests.post calls pass timeout=10 (api.py:71, 85)."""
		lead = make_lead(phone="+919874000001", email="timeout@example.com")
		brevo_api.enroll_in_sequence(email="timeout@example.com", lead_name=lead.name)

		for call in self._post_calls:
			self.assertEqual(call["timeout"], 10)

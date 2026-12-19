import json
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from .api.views import API_RATE_LIMITS, _token_rate_limit_key
from .middleware import ClientIPMiddleware
from .rate_limit import consume, hash_key

TOKEN_ADDRESS_LIMIT = API_RATE_LIMITS["token_address"]["limit"]


class ClientIPMiddlewareTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def _request(self, **meta):
        return self.factory.get("/", **meta)

    @override_settings(TRUSTED_PROXY=False)
    def test_no_proxy_uses_remote_addr(self):
        request = self._request(REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="1.2.3.4")
        ClientIPMiddleware(lambda r: r)(request)
        self.assertEqual(request.client_ip, "10.0.0.1")

    @override_settings(TRUSTED_PROXY=True)
    def test_trusted_proxy_uses_x_forwarded_for(self):
        # Der Proxy hängt die echte Client-IP rechts an; links stehende
        # Einträge stammen vom Client und werden ignoriert.
        request = self._request(REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="1.2.3.4, 203.0.113.7")
        ClientIPMiddleware(lambda r: r)(request)
        self.assertEqual(request.client_ip, "203.0.113.7")

    @override_settings(TRUSTED_PROXY=True)
    def test_trusted_proxy_with_oversize_ip_falls_back(self):
        request = self._request(REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="x" * 200)
        ClientIPMiddleware(lambda r: r)(request)
        self.assertEqual(request.client_ip, "unknown")

    def test_missing_remote_addr_returns_unknown(self):
        request = self._request()
        ClientIPMiddleware(lambda r: r)(request)
        self.assertIn(request.client_ip, ["unknown", "127.0.0.1"])


class RateLimitConsumeTests(TestCase):
    @override_settings(RATELIMIT_KEY_SALT="test-salt")
    def test_consume_returns_true_within_limit(self):
        for _ in range(3):
            self.assertTrue(consume("test-bucket", "k1", limit=3, window_seconds=60))

    @override_settings(RATELIMIT_KEY_SALT="test-salt")
    def test_consume_returns_false_over_limit(self):
        for _ in range(2):
            consume("test-bucket-over", "k1", limit=2, window_seconds=60)
        self.assertFalse(consume("test-bucket-over", "k1", limit=2, window_seconds=60))

    @override_settings(RATELIMIT_KEY_SALT="test-salt")
    def test_consume_isolates_per_key(self):
        for _ in range(2):
            consume("test-bucket-isolate", "kA", limit=2, window_seconds=60)
        self.assertTrue(consume("test-bucket-isolate", "kB", limit=2, window_seconds=60))

    @override_settings(RATELIMIT_KEY_SALT="test-salt")
    def test_consume_isolates_per_bucket(self):
        consume("test-bucket-X", "k1", limit=1, window_seconds=60)
        self.assertTrue(consume("test-bucket-Y", "k1", limit=1, window_seconds=60))

    def test_hash_key_uses_salt(self):
        with override_settings(RATELIMIT_KEY_SALT="salt-A"):
            hash_a = hash_key("k1")
        with override_settings(RATELIMIT_KEY_SALT="salt-B"):
            hash_b = hash_key("k1")
        self.assertNotEqual(hash_a, hash_b)
        self.assertEqual(len(hash_a), 64)


class TokenRateLimitKeyTests(TestCase):
    """Regression: /token/ is documented (openapi_v1.yaml) as a JSON POST, but
    the key used request.POST, which is empty for JSON bodies, so the
    per-username bucket silently collapsed to IP-only."""

    def setUp(self):
        self.factory = RequestFactory()

    def _json_post(self, payload, ip="10.0.0.9"):
        request = self.factory.post(
            "/api/v1/token/",
            data=json.dumps(payload),
            content_type="application/json",
        )
        request.client_ip = ip
        return request

    def test_json_body_username_is_part_of_key(self):
        key = _token_rate_limit_key(self._json_post({"username": "alice", "password": "x"}))
        self.assertEqual(key, "10.0.0.9|alice")

    def test_distinct_usernames_from_same_ip_get_distinct_keys(self):
        alice = _token_rate_limit_key(self._json_post({"username": "alice"}))
        bob = _token_rate_limit_key(self._json_post({"username": "bob"}))
        self.assertNotEqual(alice, bob)

    def test_form_encoded_username_still_works(self):
        request = self.factory.post("/api/v1/token/", data={"username": "carol"})
        request.client_ip = "10.0.0.9"
        self.assertEqual(_token_rate_limit_key(request), "10.0.0.9|carol")

    def test_missing_username_is_empty_component(self):
        key = _token_rate_limit_key(self._json_post({"password": "x"}))
        self.assertEqual(key, "10.0.0.9|")


class TokenEndpointAddressLimitTests(TestCase):
    """Regression: /token/ zählte nur je Adresse *und* Benutzername. Mit immer
    neuen Namen lief eine Adresse deshalb unbegrenzt durch, und jede Anfrage
    legte eine Zeile in ``RateLimit`` an."""

    def setUp(self):
        # Feste Uhr für die Zähler: Die Fenster sind an die volle Minute
        # gebunden. Wechselt sie mitten im Test, beginnt ein neuer Zähler.
        frozen = timezone.make_aware(datetime(2026, 11, 3, 12, 0, 30))
        patcher = mock.patch("core.rate_limit.timezone", SimpleNamespace(now=lambda: frozen))
        patcher.start()
        self.addCleanup(patcher.stop)

    def _post(self, username, ip="203.0.113.9", path="/api/v1/token/"):
        return self.client.post(
            path,
            data=json.dumps({"username": username, "password": "falsch"}),
            content_type="application/json",
            REMOTE_ADDR=ip,
        )

    def _exhaust(self, ip="203.0.113.9"):
        return [self._post(f"konto-{n}", ip=ip).status_code for n in range(TOKEN_ADDRESS_LIMIT)]

    def test_many_usernames_from_one_address_are_limited(self):
        self.assertEqual(set(self._exhaust()), {401})
        response = self._post("noch-ein-konto")
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json()["error"]["code"], "rate_limit")
        self.assertEqual(response["Retry-After"], "60")

    def test_refused_requests_add_no_rows(self):
        from .models import RateLimit

        self._exhaust()
        before = RateLimit.objects.count()
        for n in range(5):
            self.assertEqual(self._post(f"weiter-{n}").status_code, 429)
        self.assertEqual(RateLimit.objects.count(), before)

    def test_other_address_is_not_affected(self):
        self._exhaust()
        self.assertEqual(self._post("konto-0", ip="203.0.113.10").status_code, 401)

    def test_german_alias_shares_the_limit(self):
        self._exhaust()
        self.assertEqual(self._post("konto-x", path="/api/v1/anmeldung/").status_code, 429)

    def test_ipv6_counts_per_64_network(self):
        codes = [
            self._post(f"konto-{n}", ip=f"2001:db8:1:2::{n + 1:x}").status_code
            for n in range(TOKEN_ADDRESS_LIMIT + 1)
        ]
        self.assertEqual(codes[-1], 429)

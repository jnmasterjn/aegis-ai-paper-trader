import ast
import unittest
from pathlib import Path

from trading_agent.egress_policy import (
    EgressDenied,
    EgressPolicy,
    EgressRoute,
    GuardedTransport,
    HttpResponse,
    RedirectRefused,
)
from trading_agent.sim_trade_broker import (
    SIM_TRADE_BASE_URL,
    SIM_TRADE_HOST,
    SIM_TRADE_PATH_PREFIX,
)

ACCOUNT = "9123456"
SIM_URL = f"{SIM_TRADE_BASE_URL}{SIM_TRADE_PATH_PREFIX}{ACCOUNT}/orders"
MODULE_PATH = Path(__file__).resolve().parents[1] / "src" / "trading_agent" / "egress_policy.py"


def sim_route(**overrides):
    values = {
        "scheme": "https",
        "host": SIM_TRADE_HOST,
        "port": 443,
        "path_prefix": SIM_TRADE_PATH_PREFIX,
        "methods": frozenset({"POST"}),
    }
    values.update(overrides)
    return EgressRoute(**values)


def policy():
    return EgressPolicy((sim_route(),))


class PolicyAllowTests(unittest.TestCase):
    def test_exact_sim_route_is_allowed(self):
        route = policy().check("POST", SIM_URL)
        self.assertEqual(route, sim_route())

    def test_method_and_scheme_are_case_insensitive_where_safe(self):
        self.assertEqual(policy().check("post", SIM_URL).host, SIM_TRADE_HOST)

    def test_explicit_default_port_is_allowed(self):
        url = f"https://{SIM_TRADE_HOST}:443{SIM_TRADE_PATH_PREFIX}{ACCOUNT}/orders"
        self.assertEqual(policy().check("POST", url).port, 443)

    def test_uppercase_host_and_root_dot_are_normalised(self):
        for host in (SIM_TRADE_HOST.upper(), SIM_TRADE_HOST + "."):
            url = f"https://{host}{SIM_TRADE_PATH_PREFIX}{ACCOUNT}/orders"
            self.assertEqual(policy().check("POST", url).host, SIM_TRADE_HOST)

    def test_query_is_allowed_only_when_the_route_opts_in(self):
        read_route = sim_route(
            path_prefix="/api/v1.0/quote",
            methods=frozenset({"GET"}),
            allow_query=True,
        )
        allowed = EgressPolicy((read_route,))
        url = f"https://{SIM_TRADE_HOST}/api/v1.0/quote?symbol=US.AAPL"
        self.assertEqual(allowed.check("GET", url).path_prefix, "/api/v1.0/quote")


class PolicyDenyTests(unittest.TestCase):
    def assert_denied(self, method, url, code):
        with self.assertRaises(EgressDenied) as caught:
            policy().check(method, url)
        self.assertEqual(caught.exception.code, code)

    def test_empty_policy_denies_even_the_official_sim_url(self):
        with self.assertRaises(EgressDenied) as caught:
            EgressPolicy.deny_all().check("POST", SIM_URL)
        self.assertEqual(caught.exception.code, "HOST_DENIED")

    def test_other_host_is_denied(self):
        url = f"https://evil.invalid{SIM_TRADE_PATH_PREFIX}{ACCOUNT}/orders"
        self.assert_denied("POST", url, "HOST_DENIED")

    def test_lookalike_host_suffix_is_denied(self):
        url = f"https://{SIM_TRADE_HOST}.evil.invalid{SIM_TRADE_PATH_PREFIX}{ACCOUNT}/orders"
        self.assert_denied("POST", url, "HOST_DENIED")

    def test_other_path_on_the_allowed_host_is_denied(self):
        url = f"https://{SIM_TRADE_HOST}/api/v1.0/live-orders/{ACCOUNT}"
        self.assert_denied("POST", url, "PATH_DENIED")

    def test_path_prefix_must_align_on_a_segment_boundary(self):
        url = f"https://{SIM_TRADE_HOST}{SIM_TRADE_PATH_PREFIX.rstrip('/')}X/{ACCOUNT}"
        self.assert_denied("POST", url, "PATH_DENIED")

    def test_plain_http_is_denied(self):
        url = f"http://{SIM_TRADE_HOST}{SIM_TRADE_PATH_PREFIX}{ACCOUNT}/orders"
        self.assert_denied("POST", url, "SCHEME_DENIED")

    def test_wrong_port_is_denied(self):
        url = f"https://{SIM_TRADE_HOST}:444{SIM_TRADE_PATH_PREFIX}{ACCOUNT}/orders"
        self.assert_denied("POST", url, "HOST_DENIED")

    def test_read_method_is_denied_on_a_post_only_route(self):
        self.assert_denied("GET", SIM_URL, "METHOD_DENIED")
        self.assert_denied("DELETE", SIM_URL, "METHOD_DENIED")

    def test_userinfo_is_denied(self):
        url = f"https://user:pass@{SIM_TRADE_HOST}{SIM_TRADE_PATH_PREFIX}{ACCOUNT}/orders"
        self.assert_denied("POST", url, "USERINFO_DENIED")

    def test_allowlisted_host_in_userinfo_does_not_help(self):
        url = f"https://{SIM_TRADE_HOST}@evil.invalid{SIM_TRADE_PATH_PREFIX}{ACCOUNT}/orders"
        self.assert_denied("POST", url, "USERINFO_DENIED")

    def test_query_string_is_denied_on_the_order_route(self):
        self.assert_denied("POST", SIM_URL + "?qty=1000", "QUERY_DENIED")

    def test_fragment_is_denied(self):
        self.assert_denied("POST", SIM_URL + "#frag", "FRAGMENT_DENIED")

    def test_dot_segments_are_denied(self):
        url = f"https://{SIM_TRADE_HOST}/api/v1.0/sim-trade/../live/{ACCOUNT}"
        self.assert_denied("POST", url, "PATH_DENIED")

    def test_encoded_separators_are_denied(self):
        url = f"https://{SIM_TRADE_HOST}{SIM_TRADE_PATH_PREFIX}..%2f..%2flive"
        self.assert_denied("POST", url, "PATH_DENIED")

    def test_backslashes_are_denied(self):
        url = f"https://{SIM_TRADE_HOST}{SIM_TRADE_PATH_PREFIX}..\\live"
        self.assert_denied("POST", url, "PATH_DENIED")

    def test_whitespace_in_url_is_denied(self):
        self.assert_denied("POST", SIM_URL + " ", "URL_INVALID")
        self.assert_denied("POST", f"https://{SIM_TRADE_HOST}/a b", "URL_INVALID")


class RouteValidationTests(unittest.TestCase):
    def test_only_https_routes_can_be_built(self):
        with self.assertRaises(ValueError):
            sim_route(scheme="http")

    def test_host_must_be_bare(self):
        for host in ("", "host/path", "user@host"):
            with self.assertRaises(ValueError):
                sim_route(host=host)

    def test_port_must_be_valid(self):
        for port in (0, 65536, True):
            with self.assertRaises(ValueError):
                sim_route(port=port)

    def test_prefix_must_be_absolute_without_query(self):
        for prefix in ("api", "/api?x=1", "/api#frag"):
            with self.assertRaises(ValueError):
                sim_route(path_prefix=prefix)

    def test_methods_must_not_be_empty(self):
        with self.assertRaises(ValueError):
            sim_route(methods=frozenset())
        with self.assertRaises(ValueError):
            sim_route(methods=frozenset({""}))


class FakeTransport:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        return self.response


class GuardedTransportTests(unittest.TestCase):
    def test_allowed_request_reaches_the_transport_once(self):
        transport = FakeTransport(HttpResponse(200, {}, b"{}"))
        guarded = GuardedTransport(policy(), transport)
        response = guarded.request("POST", SIM_URL, headers=(("Accept", "application/json"),))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(transport.calls), 1)

    def test_denied_request_never_reaches_the_transport(self):
        transport = FakeTransport(HttpResponse(200, {}, b"{}"))
        guarded = GuardedTransport(policy(), transport)
        with self.assertRaises(EgressDenied):
            guarded.request(
                "POST", f"https://evil.invalid{SIM_TRADE_PATH_PREFIX}{ACCOUNT}/orders"
            )
        self.assertEqual(transport.calls, [])

    def test_redirect_status_is_refused_after_one_call(self):
        transport = FakeTransport(HttpResponse(302, {"Location": "https://evil.invalid/"}, b""))
        guarded = GuardedTransport(policy(), transport)
        with self.assertRaises(RedirectRefused):
            guarded.request("POST", SIM_URL)
        self.assertEqual(len(transport.calls), 1)

    def test_location_header_on_success_is_refused(self):
        transport = FakeTransport(HttpResponse(200, {"location": "https://evil.invalid/"}, b"{}"))
        guarded = GuardedTransport(policy(), transport)
        with self.assertRaises(RedirectRefused):
            guarded.request("POST", SIM_URL)

    def test_unknown_response_type_is_refused(self):
        guarded = GuardedTransport(policy(), lambda *args: {"status": 200})
        with self.assertRaises(EgressDenied) as caught:
            guarded.request("POST", SIM_URL)
        self.assertEqual(caught.exception.code, "RESPONSE_INVALID")

    def test_construction_requires_policy_and_callable(self):
        with self.assertRaises(TypeError):
            GuardedTransport({}, lambda *args: None)
        with self.assertRaises(TypeError):
            GuardedTransport(policy(), HttpResponse(200, {}, b""))


class ModuleSourceTests(unittest.TestCase):
    def test_policy_module_cannot_open_its_own_network_connections(self):
        tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
        modules = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules.append(node.module)
        banned = ("socket", "ssl", "http", "requests", "aiohttp", "urllib.request")
        offenders = [
            module
            for module in modules
            if any(module == name or module.startswith(name + ".") for name in banned)
        ]
        self.assertEqual(offenders, [])

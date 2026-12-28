"""Offline protocol checks. No credential lookup or backend process."""

import json
import subprocess
import unittest
from pathlib import Path

BINARY = Path(__file__).resolve().parents[1] / "cib"
INIT = {"clientInfo": {"name": "client", "version": "2"}}


def request(method, params=None, key=1):
    return json.dumps(
        {"method": method, "params": {} if params is None else params, "id": key}
    )


def run(*lines, secret=""):
    child = subprocess.run(
        [BINARY, "app-server", "--native"],
        input="\r\n".join(lines),
        text=True,
        capture_output=True,
        timeout=5,
        check=True,
        env={"HOME": "/tmp/home", "CIB_CODEX": "/missing", "OPENAI_API_KEY": secret},
    )
    if secret and secret in child.stdout + child.stderr:
        raise AssertionError("credential exposed")
    return [json.loads(line) for line in child.stdout.splitlines()]


class Server(unittest.TestCase):
    def test_diagnostics(self):
        init = {**INIT, "capabilities": {"experimentalApi": True}}
        query = request("server/diagnostics")
        before, _, duplicate, denied = run(
            query, request("initialize", INIT), request("initialize", init), query
        )
        self.assertEqual(before["error"]["message"], "Not initialized")
        self.assertEqual(duplicate["error"]["code"], -32600)
        self.assertEqual(denied["error"], {
            "code": -32600,
            "message": "server/diagnostics requires experimentalApi capability",
        })
        _, first, invalid, second = run(
            request("initialize", init), query,
            request("server/diagnostics", "bad"), query, secret="not-for-diagnostics",
        )
        self.assertEqual(invalid["error"]["code"], -32602)
        for reply in (first, second):
            result = reply["result"]
            self.assertEqual(result["gauges"], [{"name": "app.requests.in_flight", "value": 1}])
            process = result["process"]
            self.assertEqual(set(process), {"id", "residentMemoryBytes", "physicalFootprintBytes"})
            self.assertGreater(process["id"], 0)
            self.assertGreater(process["residentMemoryBytes"], 0)
        self.assertEqual(first["result"]["process"]["id"], second["result"]["process"]["id"])

    def test_protocol(self):
        key = 'a"🦀' * 3000
        before, bad, init, duplicate, account, status = run(
            request("account/read"),
            request("initialize"),
            request("initialize", INIT, key),
            '{"method":"initialized"}',
            request("initialize", INIT),
            request("account/read"),
            request("getAuthStatus"),
        )
        self.assertEqual(before["error"]["code"], -32600)
        self.assertEqual(bad["error"]["code"], -32602)
        self.assertEqual(init["id"], key)
        self.assertEqual(init["result"]["codexHome"], "/tmp/home/.codex")
        self.assertEqual(duplicate["error"]["code"], -32600)
        self.assertIsNone(account["result"]["account"])
        self.assertIsNone(status["result"]["authMethod"])

    def test_nested_parameters(self):
        invalid = [
            {"experimentalApi": "true"},
            {"requiredHumanApproval": None},
            {"extensions": []},
            {"optOutNotificationMethods": [5]},
            {"explicitGatewayOauth": True},
            {"requestAttestation": True},
        ]
        valid = {
            "experimentalApi": True,
            "extensions": {"example": {"nested": [42, None, "ok"]}},
            "optOutNotificationMethods": ["thread/started"],
        }
        replies = run(
            *(request("initialize", {**INIT, "capabilities": c}) for c in invalid),
            request("initialize", {**INIT, "capabilities": valid}),
            request("account/read", {"refreshToken": "false"}),
            '{"id":1,"method":"account/read","params":{"refreshToken":false,"refreshToken":true}}',
        )
        self.assertEqual(
            [r.get("error", {}).get("code") for r in replies],
            [-32602] * len(invalid) + [None, -32602, -32602],
        )

    def test_credentials(self):
        _, account, auth, export, refresh = run(
            request("initialize", INIT),
            request("account/read"),
            request("getAuthStatus"),
            request("getAuthStatus", {"includeToken": True}),
            request("account/read", {"refreshToken": True}),
            secret="unique-local-test-value",
        )
        self.assertEqual(account["result"]["account"], {"type": "apiKey"})
        self.assertEqual(auth["result"]["authMethod"], "apikey")
        self.assertIsNone(auth["result"]["authToken"])
        for response in (export, refresh):
            self.assertEqual(response["error"]["code"], -32602)

    def test_errors(self):
        responses = run(
            "{",
            "{}{}",
            request("initialize", INIT, True),
            request("initialize", INIT),
            request("account/read", False),
            request("thread/start"),
            request("unknown"),
        )
        self.assertEqual(
            [r.get("error", {}).get("code") for r in responses],
            [-32700, -32700, -32600, None, -32602, -32601, -32601],
        )
        self.assertNotEqual(responses[-2]["error"], responses[-1]["error"])


if __name__ == "__main__":
    unittest.main()

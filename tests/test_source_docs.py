"""Read documentation through the launcher against changing, uncommitted source."""

import html
import json
import re
import os
import signal
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urljoin
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "quality"
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / ".quality"))
from doc_reader import Reader
from source_docs import read_document


def document(root, name, symbol, model):
    return read_document(root, name, symbol, model, (root / name).read_bytes())[2]


class SourceDocs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve()
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        self.env = dict(
            os.environ,
            NODE_PATH=str(ROOT / "tests/typescript/node_modules"),
            XDG_DATA_HOME=cache.name,
        )
        self.http = build_opener(ProxyHandler({}))

    def launch(self, tool, *args):
        process = subprocess.Popen(
            [tool, *args, "--no-open"],
            cwd=ROOT,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        def close():
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
            process.communicate(timeout=10)

        self.addCleanup(close)
        url = process.stdout.readline().strip()
        if not url:
            self.fail(process.stderr.read())
        self.assertTrue(url.startswith("http://127.0.0.1:"))
        return url

    def get(self, url):
        with self.http.open(url, timeout=10) as response:
            return response.read().decode()

    def test_browser_document_updates_from_the_working_tree(self):
        path = self.repo / "pricing.py"
        original = """raise RuntimeError("never execute")
def shipping(total):
    if total >= 50:
        return 0
    return 5
"""
        path.write_text(original)
        url = self.launch(
            TOOL, "--project", self.repo, "docs", "pricing.py", "--symbol", "shipping"
        )
        revision = urljoin(url, "revision?file=pricing.py")
        initial = self.get(revision)
        page = self.get(url)
        self.assertIn("<h1>Shipping</h1>", page)
        self.assertIn("is at least 50, it returns 0. Otherwise, it returns 5.", page)
        self.assertIn('<details id="source">', page)
        self.assertNotIn("never execute", page)
        path.write_text(original.replace("50", "80"))
        self.assertNotEqual(self.get(revision), initial)
        self.assertIn("is at least 80", self.get(url))
        path.write_text("def shipping(:")
        with self.assertRaises(HTTPError) as error:
            self.get(url)
        self.assertEqual(error.exception.code, 422)
        with error.exception as response:
            self.assertIn("Documentation unavailable", response.read().decode())
        path.write_text(original)
        self.assertEqual(self.get(revision), initial)
        self.assertEqual(self.get(url), page)
        self.assertEqual(list(self.repo.iterdir()), [path])

    def test_library_and_source_are_read_only_and_escaped(self):
        (self.repo / "sample.py").write_text(
            'def html(): return "<script>alert(1)</script>"'
        )
        reader = Reader(self.repo)
        self.assertIn("sample.py", reader.page(None, None, "files")[1])
        (self.repo / "extra.py").write_text("")
        self.assertIn("extra.py", reader.page(None, None, "files")[1])
        page = reader.page("sample.py", "html")[1]
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertEqual(reader.page("../other.py", None)[0], 422)
        self.assertEqual(reader.page("sample.py", "missing")[0], 422)

    def test_project_and_feature_guides_connect_test_to_behavior_across_files(self):
        (self.repo / "README.md").write_text(
            "# Parcel desk\n\nCalculate parcel charges.\n"
        )
        (self.repo / "cart.py").write_text(
            'from rates import shipping\ndef checkout(total):\n    """Calculate the final charge."""\n'
            "    fee = shipping(total)\n    return total + fee\n"
            "def cancel(): return True\n"
        )
        rates = self.repo / "rates.py"
        rates.write_text(
            "def shipping(total):\n    if total >= 50:\n        return 0\n    return 5\n"
        )
        test = self.repo / "test_cart.py"
        test.write_text(
            "from cart import checkout as quote\ndef test_small_order():\n    assert quote(20) == 25\n"
        )
        reader = Reader(self.repo)
        status, page = reader.page(None, None)
        self.assertEqual(status, 200)
        for fragment in (
            "Parcel desk",
            "Calculate parcel charges.",
            "Feature map",
            "Checkout",
            "Cancel",
        ):
            self.assertIn(fragment, page)
        key = "cart.py#checkout"
        status, page = reader.page(None, None, feature=key)
        self.assertIn("<h1>Checkout</h1>", page)
        self.assertLess(
            page.index("Inside this feature"), page.index("Expected result")
        )
        self.assertIn("is at least 50", page)
        self.assertIn("feature=cart.py%23checkout&amp;file=rates.py", page)
        source = reader.page("rates.py", "shipping", feature=key)[1]
        self.assertIn('href="?feature=cart.py%23checkout">Back to Checkout', source)
        mapped = reader.page("rates.py", "shipping", "map", key)[1]
        self.assertIn('href="?#map=cart.py%23checkout">Back to the feature map', mapped)
        overview = reader.page("rates.py", "shipping", "map-overview", key)[1]
        self.assertIn('href="?#walkthroughs">Back to the feature map', overview)
        self.assertIn("file=rates.py&amp;symbol=shipping", page)
        self.assertIn("file=test_cart.py#L3", page)
        before = reader.revision(None)
        rates.write_text(rates.read_text().replace("50", "80"))
        self.assertNotEqual(before, reader.revision(None))
        self.assertIn("is at least 80", reader.page(None, None, feature=key)[1])
        self.assertEqual(reader.page(None, None, feature="missing")[0], 404)

    def test_map_updates_the_connections_when_a_function_stops_calling_a_helper(self):
        cart = self.repo / "cart.py"
        cart.write_text("from rates import fee\ndef checkout(): return fee()\n")
        (self.repo / "rates.py").write_text("def fee(): return 5\n")
        (self.repo / "test_cart.py").write_text(
            "from cart import checkout\ndef test_price(): assert checkout() == 5\n"
        )
        reader = Reader(self.repo)

        def connections():
            page = reader.page(None, None)[1]
            payload = re.search(r'data-graph="([^"]+)"', page)
            self.assertIsNotNone(
                payload, "The overview must publish its live relationships"
            )
            graph = json.loads(html.unescape(payload[1]))
            return {
                (edge["relation"], graph["nodes"][edge["to"]]["label"])
                for edge in graph["edges"]
                if edge["from"] == "cart.py#checkout"
            }

        self.assertIn(("calls", "Fee"), connections())
        self.assertIn(("tested by", "test_price"), connections())
        cart.write_text("def checkout(): return 5\n")
        self.assertNotIn(("calls", "Fee"), connections())
        self.assertIn(("tested by", "test_price"), connections())

    def implementation_calls(self, reader, file, symbol):
        page = reader.page(None, None)[1]
        payload = re.search(r'data-graph="([^"]+)"', page)
        graph = json.loads(html.unescape(payload[1]))
        url = f"?file={file}&symbol={symbol}#source"
        return [
            graph["nodes"][key]["label"] for key in graph.get("calls", {}).get(url, [])
        ]

    def test_documented_feature_can_have_two_independent_code_roots(self):
        (self.repo / "README.md").write_text(
            "# Orders\n\n## Place an order\n\nReserve stock and arrange delivery.\n\n"
            '[Reserve stock](warehouse.py "_reserve")\n\n'
            '[Arrange delivery](dispatch.py "_send")\n\n'
            "```sh\norder submit\n```\n"
        )
        (self.repo / "warehouse.py").write_text(
            "def _reserve(): return _count()\ndef _count(): return 2\n"
        )
        (self.repo / "dispatch.py").write_text(
            "def _send(): return _label()\ndef _label(): return 'ready'\n"
        )
        reader = Reader(self.repo)
        self.assertEqual(
            self.implementation_calls(reader, "warehouse.py", "_reserve"), ["_count"]
        )
        self.assertEqual(
            self.implementation_calls(reader, "dispatch.py", "_send"), ["_label"]
        )

    def test_python_tree_follows_siblings_and_a_private_helper_after_an_edit(self):
        (self.repo / "app.py").write_text(
            "from pricing import quote as price\n"
            "def checkout(items):\n    if items: return price(items) + _fee()\n"
            "def _fee(): return 1\n"
        )
        pricing = self.repo / "pricing.py"
        pricing.write_text(
            "def quote(items): return _round(sum(items))\n"
            "def _round(value): return quote([value]) if value < 0 else value\n"
        )
        reader = Reader(self.repo)
        self.assertEqual(
            self.implementation_calls(reader, "app.py", "checkout"), ["quote", "_fee"]
        )
        self.assertEqual(
            self.implementation_calls(reader, "pricing.py", "quote"), ["_round"]
        )
        self.assertEqual(
            self.implementation_calls(reader, "pricing.py", "_round"), ["quote"]
        )
        pricing.write_text("def quote(items): return sum(items)\n")
        self.assertEqual(self.implementation_calls(reader, "pricing.py", "quote"), [])

    def test_typescript_tree_resolves_arrow_functions_and_excludes_callback_bodies(
        self,
    ):
        (self.repo / "app.ts").write_text(
            "import {rate as price} from './rates';\n"
            "const fee = () => 1;\n"
            "export function checkout(n: number) {\n"
            "  const later = () => unused();\n"
            "  if (n) return price(n) + fee();\n"
            "}\nfunction unused() {}\n"
        )
        (self.repo / "rates.ts").write_text(
            "export function rate(n: number) { return Math.ceil(tax(n)); }\n"
            "function tax(n: number) { return n * 1.1; }\n"
        )
        with patch.dict(os.environ, self.env):
            reader = Reader(self.repo)
            self.assertEqual(
                self.implementation_calls(reader, "app.ts", "checkout"), ["rate", "fee"]
            )
            self.assertEqual(
                self.implementation_calls(reader, "rates.ts", "rate"), ["tax"]
            )

    def test_decision_map_follows_edits_to_a_function_and_keeps_other_paths_readable(
        self,
    ):
        source = self.repo / "parcel.py"
        source.write_text(
            "def shipping(total):\n    if total >= 50:\n        return 0\n    else:\n        return 5\n"
        )
        reader = Reader(self.repo)

        def page():
            return (
                reader.page(None, None, feature="parcel.py#shipping")[1]
                .split("<main")[1]
                .split("</main>")[0]
            )

        self.assertIn('class="branches"', page())
        self.assertIn("is at least 50?", page())
        source.write_text(
            "def shipping(total):\n    if total >= 80:\n        return 0\n    return 9\n"
        )
        self.assertIn("is at least 80?", page())
        self.assertIn("Return 9.", page())
        source.write_text("def shipping(total): return total + 3\n")
        self.assertNotIn('class="branches"', page())
        self.assertIn("total + 3", page())

    def test_readme_workflow_and_real_policy(self):
        (self.repo / "quality").write_text("launcher")
        (self.repo / "quality.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "checks": [
                        {"id": "typecheck", "kind": "command", "argv": ["npm", "test"]}
                    ],
                }
            )
        )
        (self.repo / "README.md").write_text(
            "# Demo\n\nUse `./quality verify` to check an edit.\n\n## Deploy a preview\n\n"
            "Preview a change.\n\n```sh\nnpm run preview\n```\n\nThe preview displays the result.\n\n```text\nPreview ready\n```\n"
        )
        reader = Reader(self.repo)
        page = reader.page(None, None)[1]
        self.assertIn("Check a change", page)
        self.assertEqual(page.count('href="?feature=task-deploy-a-preview"'), 1)
        verification = reader.page(None, None, feature="verification")[1]
        self.assertIn("1 required check", verification)
        self.assertIn("typecheck", verification)
        feature = reader.page(None, None, feature="task-deploy-a-preview")[1]
        self.assertIn("<h1>Deploy a preview</h1>", feature)
        self.assertIn("npm run preview", feature)
        self.assertLess(
            feature.index("npm run preview"),
            feature.index("The preview displays the result."),
        )
        self.assertLess(
            feature.index("The preview displays the result."),
            feature.index("Preview ready"),
        )
        self.assertIn('href="?#map=task-deploy-a-preview">Feature map', feature)
        (self.repo / "quality.json").write_text("{")
        self.assertIn("Verification setup", reader.page(None, None)[1])

    def test_walkthrough_keeps_shorter_fences_inside_a_documentation_example(self):
        (self.repo / "README.md").write_text(
            "# Demo\n\nRead the examples.\n\n## Write a guide\n\n"
            "Show the command.\n\n~~~~markdown\n~~~sh\nrun-example\n~~~\n~~~~\n\n"
            "The reader shows the complete example.\n"
        )
        page = Reader(self.repo).page(None, None, feature="task-write-a-guide")[1]
        self.assertIn("~~~sh\nrun-example\n~~~", page)
        self.assertIn("The reader shows the complete example.", page)

    def test_walkthrough_with_only_an_exercise_keeps_its_instructions(self):
        (self.repo / "README.md").write_text(
            "# Parcel desk\n\n## Ship a parcel\n\n<details><summary>Steps</summary>\n\n"
            "Select a parcel.\n\n```sh\nship-parcel\n```\n\n</details>\n"
        )
        status, page = Reader(self.repo).page(None, None, feature="task-ship-a-parcel")
        self.assertEqual(status, 200)
        self.assertIn("Select a parcel.", page)
        self.assertIn("ship-parcel", page)

    def test_standalone_exercise_is_reachable_below_the_map_without_a_parent(self):
        (self.repo / "README.md").write_text(
            "# Parcels\n\n## Try a sample shipment\n\nA sample costs five.\n\n"
            "<details><summary>Try it yourself</summary>\n\n```sh\nship a-box\n```\n\n</details>\n"
        )
        (self.repo / "parcel.py").write_text("def ship(): return 5\n")
        reader = Reader(self.repo)
        page = reader.page(None, None)[1]
        url = 'href="?feature=task-try-a-sample-shipment"'
        self.assertLess(page.index("Browse all features"), page.index(url))
        map_index = page.split("Browse all features", 1)[1].split("</nav>", 1)[0]
        self.assertNotIn(url, map_index)
        self.assertIn('href="?feature=parcel.py%23ship"', map_index)
        example = reader.page(None, None, feature="task-try-a-sample-shipment")[1]
        self.assertIn("ship a-box", example)

    def test_file_rule_diagram_tracks_policy_example_and_omits_ambiguous_checks(self):
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        source = self.repo / ".quality/checks.py"
        source.parent.mkdir()
        source.write_text("def artifact(check, root): pass\n")
        readme = self.repo / "README.md"
        reader = Reader(self.repo)
        policy = {
            "version": 1,
            "checks": [{"id": "notes", "kind": "artifact", "path": "NOTES.md"}],
        }

        def change_example():
            readme.write_text(
                '# Tool\n\n## Check a file\n\nTry the file rule.\n\n[See the rule](.quality/checks.py "artifact")\n\n'
                + "```json\n"
                + json.dumps(policy)
                + "\n```\n"
            )
            return reader.page(None, None, feature="task-check-a-file")[1]

        self.assertIn("Does <code>NOTES.md</code>", change_example())
        policy["checks"][0].update(path="release.txt", sha256="a" * 64)
        self.assertIn("Does <code>release.txt</code>", change_example())
        self.assertIn("required SHA-256 digest", change_example())
        policy["checks"].append(
            {"id": "other", "kind": "artifact", "path": "README.md"}
        )
        self.assertNotIn('class="decision"', change_example())

    def test_walkthrough_evidence_tracks_its_named_declaration(self):
        (self.repo / "README.md").write_text(
            '# Demo\n\nCheck a receipt.\n\n## <a name="receipt"></a>Check the total\n\n'
            'A negative total fails.\n\n[See the rule](order.py "Order.total")\n\n'
            "<details><summary>Try it yourself</summary>\n\n```sh\nverify-order\n```\n\n</details>\n"
        )
        source = self.repo / "order.py"
        body = "class Order:\n    def total(self): return 9\n"
        source.write_text(body)
        reader = Reader(self.repo)

        def walkthrough():
            status, html = reader.page(None, None, feature="task-receipt")
            self.assertEqual(status, 200)
            return html

        def source_excerpt():
            status, html = reader.page(
                "order.py", "Order.total", feature="task-receipt"
            )
            self.assertEqual(status, 200)
            return html.split('<details id="source" open>', 1)[1].split(
                "</details>", 1
            )[0]

        self.assertIn("symbol=Order.total", walkthrough())
        self.assertIn('id="L2"', source_excerpt())
        source.write_text("\n" + body)
        self.assertIn('id="L3"', source_excerpt())
        self.assertNotIn('id="L2"', source_excerpt())
        source.write_text(body.replace("def total", "def subtotal"))
        self.assertNotIn("See the rule", walkthrough())
        self.assertIn("verify-order", walkthrough())

    def test_navigation_coverage_reports_executed_source_lines(self):
        report = self.repo / "coverage.xml"
        subprocess.run(
            [sys.executable, "-B", ROOT / "tests/reader_coverage.py", report],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        sources = ET.parse(report).findall(".//class")
        self.assertEqual(
            [s.get("filename") for s in sources], [".quality/reader_navigation.py"]
        )
        self.assertTrue(
            any(int(line.attrib["hits"]) for line in sources[0].findall("lines/line"))
        )

    def test_typescript_feature_example_uses_project_imports(self):
        (self.repo / "price.ts").write_text(
            "export function price(q: number) {return q * 2;}"
        )
        (self.repo / "price.test.ts").write_text(
            'import {price as charge} from "./price";\nit("doubles quantity", () => {expect(charge(3)).toBe(6);});'
        )
        reader = Reader(self.repo)
        with patch.dict(os.environ, NODE_PATH=self.env["NODE_PATH"]):
            status, page = reader.page(None, None, feature="price.ts#price")
        self.assertEqual(status, 200)
        self.assertIn("charge(3)", page)
        self.assertIn("Expected result", page)
        self.assertIn("file=price.test.ts#L2", page)

    def test_installed_launchers_open_a_project_source_page(self):
        (self.repo / "tax.ts").write_text(
            "export class Tax { rate(total: number) {return total < 50 ? 1 : 2;} }"
        )
        (self.repo / "tag.jsx").write_text(
            "export const Tag = ({name}) => <span>{name}</span>;"
        )

        def setup(*args):
            subprocess.run(
                [TOOL, *args], cwd=ROOT, env=self.env, check=True, capture_output=True
            )

        setup("init", self.repo)
        url = self.launch(
            self.repo / "quality", "docs", "tax.ts", "--symbol", "Tax.rate"
        )
        self.assertIn("<h1>Rate</h1>", self.get(url))
        self.assertIn(
            "&lt;span&gt;", self.get(urljoin(url, "?file=tag.jsx&symbol=Tag"))
        )
        with tempfile.TemporaryDirectory() as store:
            self.env["XDG_DATA_HOME"] = store
            thin = self.repo / "consumer"
            thin.mkdir()
            (thin / "value.py").write_text("def value(): return 12")
            setup("install-runtime")
            setup("init", thin, "--thin")
            url = self.launch(thin / "quality", "docs", "value.py", "--symbol", "value")
            self.assertIn("Returns 12.", self.get(url))
            self.assertFalse((thin / ".quality").exists())

    @patch("source_docs.http.client.HTTPConnection")
    def test_prose_uses_current_numbered_source_and_rejects_stale_generation(
        self, connect
    ):
        path = self.repo / "fees.py"
        path.write_text("def other(): pass\n\ndef fee():\n    return 7\n")
        connection = connect.return_value
        response = connection.getresponse.return_value
        response.status = 200
        response.read.return_value = (
            b'{"done":true,"message":{"content":"The fee is seven (line 4)."}}'
        )
        result = document(self.repo, "fees.py", "fee", "reader")
        self.assertIn("The fee is seven", result)
        connect.assert_called_with("127.0.0.1", 11434, timeout=120)
        method, endpoint, body, _ = connection.request.call_args.args
        self.assertEqual((method, endpoint), ("POST", "/api/chat"))
        payload = json.loads(body)
        self.assertEqual((payload["model"], payload["stream"]), ("reader", False))
        prompt = payload["messages"][1]["content"]
        self.assertIn("3 | def fee():\n4 |     return 7", prompt)
        self.assertNotIn("other", prompt)

        def edit_during_request():
            path.write_text("def fee(): return 8\n")
            return response

        connection.getresponse.side_effect = edit_during_request
        with self.assertRaisesRegex(ValueError, "changed during generation"):
            document(self.repo, "fees.py", "fee", "reader")

    @patch("source_docs.http.client.HTTPConnection")
    def test_focused_typescript_prose_selects_only_the_named_declaration(self, connect):
        (self.repo / "fees.ts").write_text("const other = () => 9, fee = () => 7;\n")
        response = connect.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = (
            b'{"done":true,"message":{"content":"Returns seven."}}'
        )
        with patch.dict(os.environ, NODE_PATH=self.env["NODE_PATH"]):
            document(self.repo, "fees.ts", "fee", "reader")
        payload = json.loads(connect.return_value.request.call_args.args[2])
        self.assertEqual(
            payload["messages"][1]["content"], "fees.ts\n1 | fee = () => 7"
        )

    @patch("source_docs.http.client.HTTPConnection")
    def test_whole_file_prose_handles_other_languages_and_model_errors(self, connect):
        (self.repo / "fee.rs").write_text("fn fee() -> i32 { 7 }")
        response = connect.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = (
            b'{"done":true,"message":{"content":"Returns seven."}}'
        )
        self.assertIn("Returns seven.", document(self.repo, "fee.rs", None, "reader"))
        response.status = 404
        with self.assertRaisesRegex(ValueError, "HTTP 404"):
            document(self.repo, "fee.rs", None, "missing-model")
        response.status = 200
        response.read.return_value = (
            b'{"done":false,"message":{"content":"unfinished"}}'
        )
        with self.assertRaisesRegex(ValueError, "no completed explanation"):
            document(self.repo, "fee.rs", None, "reader")


if __name__ == "__main__":
    unittest.main(verbosity=2)

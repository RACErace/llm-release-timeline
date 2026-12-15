import unittest

from collector import accept_snapshot, already_catalogued, event_id
from sources import page_items, registry


SOURCE = next(s for s in registry() if s["id"] == "minimax-api")
CHECKED = "2026-12-03T15:55:00+00:00"
GUIDE = """# Model Invocation
## Model Overview
M4 is available on the API. MiniMax-M9 is not available.
### Supported Models
| Model Name | Context Window | Description |
| :- | :- | :- |
| MiniMax-M4 | 1,000,000 | Open-weight flagship |
| MiniMax-M3.1-Flash | 1,000,000 | Coding |
| MiniMax-M3 | 1,000,000 | Coding |
| MiniMax-H3 | 1,000,000 | Video |
## URL Configuration
| Model Name | Context Window | Description |
| MiniMax-M8 | 1,000,000 | Non-supported example |
"""


def html_table(*models):
    return (
        "<table><thead><tr><th>Model Name</th><th>Context Window</th>"
        "<th>Description</th></tr></thead><tbody>"
        + "".join(f"<tr><td><code>{model}</code></td><td>1,000,000</td>"
                  "<td>Test</td></tr>" for model in models)
        + "</tbody></table>"
    )


def read(raw=GUIDE):
    return {r["id"]: r for r in page_items(SOURCE, raw.encode())}


class MiniMaxAPITests(unittest.TestCase):
    def test_bootstrap_and_dedup(self):
        snapshot = read()
        self.assertEqual({r["name"] for r in snapshot.values()},
                         {"MiniMax-M4", "MiniMax-M3.1-Flash", "MiniMax-M3"})
        state = {"sources": {}, "pending": {}, "delivered": {}}
        self.assertEqual(accept_snapshot(state, SOURCE, snapshot, CHECKED, []), 1)
        m4, = [r for group in state["pending"].values() for r in group.values()]
        self.assertEqual((m4["name"], m4["kind"], m4["date"]), ("MiniMax-M4", "开放 API", "2026-12-03"))
        self.assertNotEqual(event_id(m4), event_id(dict(m4, kind="开放权重")))
        self.assertTrue(already_catalogued(m4, [dict(m4, name="MiniMax M4")]))
        self.assertEqual(accept_snapshot(state, SOURCE, read(GUIDE.replace("Coding", "Updated text")),
                                         CHECKED, []), 0)
        next_model = GUIDE.replace("## URL Configuration", "| `MiniMax-M5-Preview` | 1M | Preview |\n## URL Configuration")
        self.assertEqual(accept_snapshot(state, SOURCE, read(next_model), CHECKED, []), 1)
        preview, = [r for group in state["pending"].values() for r in group.values() if r["name"] != m4["name"]]
        self.assertEqual((preview["name"], preview["date"], preview["kind"]), ("MiniMax-M5-Preview", "", "预览"))

    def test_supported_models_as_embedded_html(self):
        guide = (
            "# Model Invocation\n### Supported Models\n\nOfficial Models\n\n"
            + html_table("MiniMax-M4", "MiniMax-M4-Highspeed", "MiniMax-M3.1-Flash",
                         "MiniMax-M3", "MiniMax-H3")
            + "\n\nThird-Party Models\n\n"
            + html_table("DeepSeek-Flash", "MiniMax-M88")
            + "\n\n## Calling Example\n" + html_table("MiniMax-M99")
        )
        snapshot = read(guide)
        self.assertEqual({r["name"] for r in snapshot.values()},
                         {"MiniMax-M4", "MiniMax-M4-Highspeed", "MiniMax-M3.1-Flash", "MiniMax-M3"})
        state = {"sources": {}, "pending": {}, "delivered": {}}
        accept_snapshot(state, SOURCE, read(), CHECKED, [])
        self.assertEqual(accept_snapshot(state, SOURCE, snapshot, CHECKED, []), 1)
        highspeed = next(r for group in state["pending"].values() for r in group.values()
                         if r["name"] == "MiniMax-M4-Highspeed")
        self.assertEqual((highspeed["kind"], highspeed["date"]), ("开放 API", ""))

    def test_missing_table_is_failure(self):
        for raw in ("<html>Just a moment</html>", GUIDE.replace("Supported Models", "Other"),
                    "# Model Invocation\n### Supported Models\nThird-Party Models\n"
                    + html_table("MiniMax-M88")):
            with self.assertRaises(ValueError):
                read(raw)

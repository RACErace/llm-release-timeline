import unittest

from collector import accept_snapshot, already_catalogued, event_id
from sources import page_items, registry


SOURCE = next(s for s in registry() if s["id"] == "stepfun-api")
TABLE = """# Pricing and Rate Limits
## Pricing Details
### Pricing for Multimodal Reasoning Models
| Model | Billing unit | Input (cache miss) | Input (cache hit) | Output |
| :- | :- | :- | :- | :- |
| `step-5` | 1M tokens | $1.00 | $0.10 | $2.70 |
| `step-5-preview` | 1M tokens | $1.00 | $0.10 | $2.70 |
| `step-3.7-flash` | 1M tokens | $0.20 | $0.04 | $1.15 |
### Pricing for Reasoning Models
| Model | Billing unit | Input | Output |
| :- | :- | :- | :- |
| `step-3.5-flash-2603` | 1M tokens | $0.10 | $0.30 |
### Pricing for Vision Models
| Model | Billing unit | Input | Output |
| :- | :- | :- | :- |
| `step-1o-turbo-vision` | 1M tokens | $0.36 | $1.15 |
### Pricing for Speech Models
| Model | Billing unit | Input | Output |
| `stepaudio-3-tts` | 1M tokens | $1 | $2 |
### Pricing for Image Generation and Editing
| Model | Billing unit | Input | Output |
| `step-2x-large` | image | $1 | $2 |
## Tiered Rate Limits
"""


def read(markdown):
    return {item["id"]: item for item in page_items(SOURCE, markdown.encode())}


CHECKED = "2026-12-01T02:00:00+00:00"
PREVIEW_RECORD = {
    "org": "StepFun", "name": "Step 5 Preview", "kind": "预览",
    "date": "2026-09-20", "url": "https://www.stepfun.com/news/step-5-preview",
}


class StepFunPricingTests(unittest.TestCase):
    def test_families_and_access_stage(self):
        rows = {x["name"]: x for x in read(TABLE).values()}
        self.assertEqual(set(rows), {
            "Step 5", "Step 5 Preview", "Step 3.7 Flash",
            "Step 3.5 Flash 2603", "Step 1o Turbo Vision",
        })
        stable, preview = rows["Step 5"], rows["Step 5 Preview"]
        self.assertEqual((stable["kind"], stable["date"]), ("开放 API", "2026-11-30"))
        self.assertEqual((preview["kind"], preview["date"]), ("预览", ""))
        self.assertNotEqual(event_id(stable), event_id(preview))
        self.assertFalse(already_catalogued(stable, [PREVIEW_RECORD]))
        self.assertTrue(already_catalogued(preview, [PREVIEW_RECORD]))
        weights = dict(stable, kind="开放权重", source="huggingface:stepfun-ai")
        self.assertNotEqual(event_id(stable), event_id(weights))

    def test_bootstrap_and_incremental_replay(self):
        state = {"sources": {}, "pending": {}, "delivered": {}}
        records = [PREVIEW_RECORD]
        self.assertEqual(accept_snapshot(state, SOURCE, read(TABLE), CHECKED, records), 1)
        self.assertEqual([r["name"] for group in state["pending"].values() for r in group.values()],
                         ["Step 5"])
        self.assertEqual(accept_snapshot(state, SOURCE, read(TABLE.replace("$2.70", "$2.80")),
                                         CHECKED, records), 0)
        future = TABLE.replace("### Pricing for Vision Models", "| `step-6` | 1M tokens | $1 | $2 |\n"
                               "### Pricing for Vision Models")
        self.assertEqual(accept_snapshot(state, SOURCE, read(future), CHECKED, records), 1)
        rows = [r for group in state["pending"].values() for r in group.values()]
        self.assertEqual({r["name"]: r["date"] for r in rows}, {"Step 5": "2026-11-30", "Step 6": ""})
        self.assertEqual(accept_snapshot(state, SOURCE, read(future), CHECKED, records), 0)

    def test_billing_period_column_and_third_party_pricing(self):
        # December 24: the multimodal table added a billing period column.
        old, rest = TABLE.split("### Pricing for Reasoning Models", 1)
        new = old.replace("| Model | Billing unit |", "| Model | Billing period | Billing unit |")
        new = new.replace("| :- | :- | :- | :- | :- |", "| :- | :- | :- | :- | :- | :- |")
        new = new.replace("| 1M tokens |", "| All day | 1M tokens |")
        new += ("| `deepseek-v4.1-flash` | Off-peak | 1M tokens | $0.15 | $0.003 | $0.60 |\n"
                "| `deepseek-v4.1-flash` | Peak | 1M tokens | $0.30 | $0.006 | $1.20 |\n")
        new += "### Pricing for Reasoning Models" + rest
        self.assertEqual(read(TABLE), read(new))
        future = new.replace("### Pricing for Reasoning Models",
                             "| `step-6` | All day | 1M tokens | $1 | $0.1 | $2 |\n"
                             "### Pricing for Reasoning Models")
        state = {"sources": {}, "pending": {}, "delivered": {}}
        records = [PREVIEW_RECORD]
        accept_snapshot(state, SOURCE, read(TABLE), CHECKED, records)
        self.assertEqual(accept_snapshot(state, SOURCE, read(new), CHECKED, records), 0)
        self.assertEqual(accept_snapshot(state, SOURCE, read(future), CHECKED, records), 1)
        rows = [r for group in state["pending"].values() for r in group.values()]
        self.assertEqual({r["name"]: r["date"] for r in rows}, {"Step 5": "2026-11-30", "Step 6": ""})

    def test_empty_required_pricing_table_is_not_a_success(self):
        invalid = TABLE.replace("| `step-3.5-flash-2603` | 1M tokens | $0.10 | $0.30 |\n", "")
        with self.assertRaises(ValueError):
            read(invalid)

    def test_interstitial_or_missing_reasoning_table_fails(self):
        for invalid in ("<html>Just a moment</html>", TABLE.replace("### Pricing for Reasoning Models",
                                                                    "### Something else")):
            with self.assertRaises(ValueError):
                read(invalid)

"""Track new model IDs in StepFun's public API pricing documentation."""

import re

from publisher_releases import Release


SECTIONS = {
    "Pricing for Multimodal Reasoning Models",
    "Pricing for Reasoning Models",
    "Pricing for Vision Models",
}
MODEL_ID = re.compile(r"step-\d[a-z0-9]*(?:\.\d+)*(?:-[a-z0-9.]+)*")
ROW_ID = re.compile(r"^\|\s*`([^`]+)`\s*\|")
# The pricing catalogue is undated. Only use a date when independently pinned
# to an explicit first-party announcement (UTC), never its page update time.
STEP_5_ANNOUNCEMENT = "https://x.com/StepFun_ai/status/2127448226731311268"


def api_releases(markdown, url):
    if not re.search(r"^# Pricing and Rate Limits\s*$", markdown, re.M):
        raise ValueError("missing StepFun API pricing document")
    section = ""
    header = False
    seen = set()
    tables = set()
    for line in markdown.splitlines():
        line = line.strip()
        if heading := re.fullmatch(r"#{1,6}\s+(.+)", line):
            section = heading[1]
            header = False
        if section not in SECTIONS:
            continue
        if line.startswith("|"):
            columns = [cell.strip() for cell in line.split("|")[1:-1]]
            # The official catalogue added a Billing period column for
            # peak/off-peak pricing, including third-party API offerings.
            # Identify the same pricing table in either layout.
            if columns[:2] == ["Model", "Billing unit"] or columns[:3] == [
                "Model", "Billing period", "Billing unit",
            ]:
                header = True
                continue
        row = ROW_ID.match(line)
        if not header or not row or not MODEL_ID.fullmatch(ident := row[1]):
            continue
        tables.add(section)
        if ident in seen:
            continue
        seen.add(ident)
        suffixes = ident.split("-")[1:]
        name = "Step " + " ".join(part.capitalize() for part in suffixes)
        stamp = ""
        kind = "预览" if "preview" in suffixes or "beta" in suffixes else "开放 API"
        evidence = "StepFun 官方 API 价目表列出了模型 ID " + ident + "。"
        target = url
        if ident == "step-5":
            stamp = "2026-11-30"
            target = "https://platform.stepfun.ai/docs/en/guides/models/step-5"
            evidence += " 独立于 Step 5 Preview。官方上线公告（UTC）： " + STEP_5_ANNOUNCEMENT
        else:
            evidence += " 价目表未标注首次上线日期，需核对发布方公告。"
        yield ident, Release(name, stamp, kind, target, evidence)
    if not seen or not SECTIONS - {"Pricing for Vision Models"} <= tables:
        raise ValueError("missing StepFun API reasoning/vision model rows")

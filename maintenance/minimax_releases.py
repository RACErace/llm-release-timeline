"""Track first-party MiniMax language API IDs without treating catalog edits as launches."""

import re

from bs4 import BeautifulSoup

from publisher_releases import Release


MODEL_ID = re.compile(r"MiniMax-M\d+(?:\.\d+)*(?:-[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*)*", re.I)
M4_REPO = "https://github.com/MiniMax-AI/MiniMax-M4"


def _model_rows(markdown):
    section = re.search(r"^#{1,6}[ \t]+Supported Models[ \t]*$", markdown, re.M)
    if not section:
        return
    # The .md endpoint can emit either pipe tables or embedded HTML. The
    # current guide also separates vendor models from third-party offerings.
    official = re.split(
        r"^[ \t]*(?:#{1,6}[ \t]+|(?:\*\*|__)?)Third-Party Models(?:\*\*|__)?[ \t]*$"
        r"|^[ \t]*#{1,6}[ \t]+(?!Official Models[ \t]*$)",
        markdown[section.end():],
        maxsplit=1,
        flags=re.M,
    )[0]
    columns = ["Model Name", "Context Window"]
    header = False
    for line in official.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            header = False
            continue
        fields = [value.strip() for value in line.split("|")[1:-1]]
        if fields[:2] == columns:
            header = True
        elif header and len(fields) >= 3:
            yield fields[0].strip("`")
    for table in BeautifulSoup(official, "html.parser").find_all("table"):
        header = False
        for row in table.find_all("tr"):
            cells = row.find_all(("th", "td"), recursive=False)
            fields = [cell.get_text(strip=True) for cell in cells]
            if fields[:2] == columns:
                header = True
            elif header and len(fields) >= 3:
                yield fields[0].strip("`")


def api_releases(markdown, url):
    if not re.search(r"^# Model Invocation\s*$", markdown, re.M):
        raise ValueError("missing MiniMax API invocation document")
    found = set()
    for ident in _model_rows(markdown):
        key = ident.casefold()
        if not MODEL_ID.fullmatch(ident) or key in found:
            continue
        found.add(key)
        kind = "预览" if re.search(r"-(?:preview|beta)(?:-|$)", key) else "开放 API"
        date = ""
        evidence = f"MiniMax 官方语言 API 支持列表包含模型 ID {ident}。首次上线日期需核对官方公告。"
        # The guide is undated. Bootstrap only M4, whose API availability was
        # verified on 2026-12-03 alongside the dated official repository.
        if key == "minimax-m4":
            date = "2026-12-03"
            evidence = (
                "12 月 3 日官方文档已确认 MiniMax-M4 可通过 API 调用；"
                "官方模型仓库表示权重尚待开放：" + M4_REPO
            )
        yield key, Release(ident, date, kind, url.removesuffix(".md") + "#supported-models", evidence)
    if not found:
        raise ValueError("missing MiniMax supported language API models")

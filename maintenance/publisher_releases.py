"""Dated first-party announcements, independent of collection and delivery state."""

import re
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup


@dataclass(frozen=True)
class Release:
    name: str
    date: str
    kind: str
    url: str
    excerpt: str


def text(node):
    return " ".join(node.get_text(" ", strip=True).replace("\ufeff", "").split())


def iso(value):
    return date.fromisoformat(value).isoformat()


def first_party(base, href):
    url = urljoin(base, href)
    target = urlsplit(url)
    if target.scheme != "https" or target.hostname != urlsplit(base).hostname:
        raise ValueError("publisher link leaves the official site")
    return url


def table_rows(table):
    """Expand publisher HTML row/column spans before interpreting column names."""
    spans = {}
    for row in table.select("tr"):
        if row.find_parent("table") is not table:
            continue
        values = []

        def carry():
            while len(values) in spans:
                column = len(values)
                value, remaining = spans.pop(column)
                values.append(value)
                if remaining > 1:
                    spans[column] = (value, remaining - 1)

        for cell in row.find_all(["th", "td"], recursive=False):
            carry()
            width, height = (int(cell.get(attr, 1)) for attr in ("colspan", "rowspan"))
            if not 1 <= width <= 32 or not 1 <= height <= 1000:
                raise ValueError("invalid publisher table span")
            value = text(cell)
            for _ in range(width):
                column = len(values)
                if column in spans:
                    raise ValueError("overlapping publisher table spans")
                values.append(value)
                if height > 1:
                    spans[column] = (value, height - 1)
        carry()
        yield values
    if spans:
        raise ValueError("unfinished publisher table span")


def named_tables(soup, required):
    found = False
    for table in ([soup] if soup.name == "table" else soup.select("table")):
        rows = table_rows(table)
        headers = next(rows, [])
        if not set(required) <= set(headers):
            continue
        found = True
        for cells in rows:
            if not cells:
                continue
            if len(cells) != len(headers):
                raise ValueError("publisher release table has an incomplete row")
            yield dict(zip(headers, cells))
    if not found:
        raise ValueError("missing publisher release table")


def huawei_releases(soup, url):
    for row in named_tables(soup, ("模型名称", "模型类型", "模型版本", "预置服务")):
        name = row["模型名称"]
        # MaaS also hosts other vendors. Their arrival is not a Huawei release.
        if not re.match(r"(?:open)?Pangu[-\d]", name, re.I):
            continue
        if row["模型类型"] not in {"文本生成", "文本对话", "多模态理解"}:
            continue
        version = row["模型版本"]
        if not re.fullmatch(r"\d{8}", version):
            # Older tables use V1/V2, which do not provide a daily release date.
            continue
        stamp = datetime.strptime(version, "%Y%m%d").date().isoformat()
        if row["预置服务"] not in {"√", "✓"}:
            continue
        yield Release(name, stamp, "开放 API", url, row.get("版本说明", name))


TENCENT_MODEL = re.compile(r"\b(?:Hy\d+(?:\.\d+)?(?:[- ](?:flash|preview|pro|lite|turbo))?|"
                           r"Hunyuan[- ][\w.-]+)\b", re.I)


def tencent_releases(soup, url):
    for row in named_tables(soup, ("动态名称", "动态描述", "发布时间")):
        if row["动态名称"] == "模型升级":
            # TokenHub can replace the model behind an unchanged API alias.
            change = re.match(r"(.+?)\s*已升级为\s*(.+?)(?=[，。,]|$)", row["动态描述"])
            if change and all(TENCENT_MODEL.fullmatch(name) for name in change.groups()):
                old, new = change.groups()
                if old.casefold() != new.casefold():
                    yield Release(new, iso(row["发布时间"]), "版本更新", url, row["动态描述"])
            continue
        if "新增支持" not in row["动态名称"]:
            continue
        for match in TENCENT_MODEL.finditer(row["动态描述"]):
            name = match[0]
            kind = "预览" if re.search(r"preview", name, re.I) else "开放 API"
            yield Release(name, iso(row["发布时间"]), kind, url, row["动态描述"])


QWEN_MODEL = re.compile(r"^(?:qwen(?![- ]?(?:image|audio|tts|asr|omni-realtime))|qwq|qvq)", re.I)
QWEN_DIALOGUE = re.compile(r"qwen-audio-\d+(?:\.\d+)*-(?:live|realtime-(?:flash|plus))", re.I)


def bailian_releases(soup, url):
    updates = soup.select(".rkb-update")
    if not updates:
        raise ValueError("missing Model Studio dated update sections")
    for update in updates:
        heading = update.select_one(".rkb-update-meta h3")
        if not heading:
            raise ValueError("missing Model Studio release date")
        stamp = iso(text(heading))
        for model in update.select(".rkb-update-body h4"):
            name = text(model)
            if not (QWEN_MODEL.search(name) or QWEN_DIALOGUE.fullmatch(name)):
                continue
            # Several models can share one dated body. Keep links and evidence local.
            parts, links, tags = [name], [], set()
            for node in model.find_next_siblings():
                if node.name == "h4":
                    break
                if "rkb-update-tags" in node.get("class", ()):
                    tags.update(text(t) for t in node.select("span"))
                parts.append(text(node))
                links.extend([node] if node.name == "a" and node.has_attr("href") else node.select("a[href]"))
            if tags & {"语音识别", "语音合成", "音频打标", "图片生成"}:
                continue
            link = next((a for a in links
                         if re.sub(r"[-\s]", "", text(a)).casefold()
                         == re.sub(r"[-\s]", "", name).casefold()), None)
            target = first_party(url, link["href"]) if link else url + "#" + update["id"]
            kind = "预览" if re.search(r"preview|预览", name, re.I) else "开放 API"
            yield Release(name, stamp, kind, target, " ".join(parts))


def ant_ling_releases(soup, url):
    dates = soup.select("main time")  # The footer has a separate last-modified date.
    if not dates:
        raise ValueError("missing Ant Ling changelog")
    for stamp in dates:
        when = datetime.strptime(text(stamp), "%Y 年 %m 月 %d 日").date().isoformat()
        updates = stamp.find_next_sibling("ul")
        if not updates or not updates.li:
            raise ValueError("missing Ant Ling updates for " + when)
        for entry in updates.find_all("li", recursive=False):
            note = text(entry)
            match = re.match(r"(开源并上线|开源发布|上线|发布)(?:(?:原生)?多模态模型)?\s*"
                             r"((?:Ling|Ring)-\d+(?:\.\d+)*(?:-\w+)*)(?=[\s，。]|$)", note, re.ASCII)
            if not match:
                continue
            if match[1].startswith("开源"):
                kind = "开放权重"
            elif re.search(r"API 调用|API，兼容", note):
                kind = "开放 API"
            else:
                continue
            yield Release(match[2], when, kind, url, note)


def thinking_releases(soup, url, get):
    cards = soup.select("a.post-item-link")
    if not cards:
        raise ValueError("missing Thinking Machines news index")
    for card in cards:
        title = card.find("h2")
        if not title:
            raise ValueError("missing Thinking Machines news title")
        title = text(title)
        match = re.match(r"(?:Introducing\s+)?(Inkling(?:[- ]\d+)?(?:[- ](?:Small|Mini|Base|Interaction))*)\b", title, re.I)
        if not match:
            continue
        name = match[1].replace("-", " ")
        stamp = card.find("time", datetime=True)
        if not stamp:
            raise ValueError("missing Thinking Machines publication date")
        published = iso(stamp["datetime"][:10])
        target = first_party(url, card["href"])
        response = get(target)
        first_party(url, response.url)
        article = BeautifulSoup(response.content, "html.parser")
        heading = article.select_one("main h1")
        if not heading or text(heading) != title:
            raise ValueError("Thinking Machines announcement title differs from index")
        body = article.select_one("article.content")
        if not body:
            raise ValueError("missing Thinking Machines announcement body")
        # Re-read dated updates even for known articles: weights can follow the
        # initial closed launch in the same article, without changing its URL.
        yield Release(name, published, "发布", target, title)
        for quote in body.select("blockquote"):
            content = text(quote)
            update = re.match(r"([A-Z][a-z]{2} \d{1,2}, \d{4}) Update:\s*(.*)", content)
            if not update:
                continue
            weight_claim = (re.escape(name).replace(r"\ ", r"[- ]")
                            + r"(?:[’']s)?\s+weights are now available\b")
            if re.search(weight_claim, update[2], re.I):
                when = datetime.strptime(update[1], "%b %d, %Y").date().isoformat()
                if when < published:
                    raise ValueError("weight release precedes the model announcement")
                yield Release(name, when, "开放权重", target, update[2])


GLM_VERSION = r"GLM-\d+(?:\.\d+)+(?:-(?:Flash|Plus|Pro|Air))?"


def zai_autoclaw_models(soup, url):
    """Only named GLM releases explicitly available through Coding Plan."""
    cards = soup.select("article.blog-card")
    if not cards:
        raise ValueError("missing AutoClaw model blog cards")
    for card in cards:
        link = card.select_one("h2 a.blog-card__link[href]")
        lead = card.select_one(".blog-card__excerpt")
        if not link or not lead:
            raise ValueError("missing AutoClaw model card title or excerpt")
        target = first_party(url, link["href"])
        path = urlsplit(target).path
        # Archived articles can move to UUIDs. Require the same complete version
        # at the start of both the launch title and excerpt in that case.
        match = re.fullmatch(rf"/en/blog/model/({GLM_VERSION})/?", path, re.I)
        excerpt = text(lead)
        if re.fullmatch(r"/en/blog/model/[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}/?", path, re.I):
            match = re.match(rf"(?:Meet )?({GLM_VERSION})(?=\s|$)", text(link), re.I)
            if not match or not re.match(re.escape(match[1]) + r"(?=[,\s]|$)", excerpt, re.I):
                continue
        if not match:
            continue
        name = match[1].upper().replace("-FLASH", "-Flash").replace(
            "-PLUS", "-Plus").replace("-PRO", "-Pro").replace("-AIR", "-Air")
        if not re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w.-])", text(link) + " " + excerpt, re.I):
            continue
        if not (
            re.search(r"\b(?:latest|new)\s+(?:flagship\s+)?model\b", excerpt, re.I)
            and re.search(r"\b(?:now integrated|now available|now accessible)\b", excerpt, re.I)
            and re.search(r"\b(?:via|through|on)\s+(?:the\s+)?GLM Coding Plan\b", excerpt, re.I)
        ):
            continue
        stamp = card.select_one("time[datetime]")
        if not stamp:
            raise ValueError("missing AutoClaw model publication date: " + path)
        target = urlsplit(target)._replace(query="", fragment="").geturl()
        yield Release(name, iso(stamp["datetime"]), "受限开放", target, excerpt)


PARSERS = {
    "huawei-maas": huawei_releases,
    "tencent-tokenhub": tencent_releases,
    "bailian-releases": bailian_releases,
    "ant-ling": ant_ling_releases,
    "zai-autoclaw-models": zai_autoclaw_models,
}

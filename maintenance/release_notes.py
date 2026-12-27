"""Publisher changelogs: explicit dates and full model names, not product features."""

import re
from copy import copy
from datetime import datetime
from urllib.parse import quote

from bs4 import BeautifulSoup

from model_scope import announcement_in_scope
from publisher_releases import Release, first_party, iso, named_tables, text
from release_text import headline_model, normalized_text


DATE = re.compile(r"\b\d{4}-\d\d-\d\d\b")
MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"


def english_date(value):
    value = value.strip()
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError("missing or invalid publisher date: " + value)


def stage(value, default="开放 API"):
    return "预览" if re.search(r"preview|\bbeta\b|预览|公测", value, re.I) else default


def section_text(heading, level=2):
    parts = []
    boundary = {"h" + str(n) for n in range(1, level + 1)}
    for node in heading.next_elements:
        if getattr(node, "name", None) in boundary:
            break
        if getattr(node, "name", None) in {"p", "li"} and not node.find_parent("li"):
            parts.append(text(node))
    return "\n".join(parts)


def deepseek(soup, url):
    headings = soup.select("article h3")
    if not headings:
        raise ValueError("missing DeepSeek release headings")
    for h in headings:
        title = text(h)
        if not re.match(r"DeepSeek[- ]", title, re.I):
            continue
        day = h.find_previous("h2")
        stamp = DATE.search(text(day)) if day else None
        if not stamp or not h.get("id"):
            raise ValueError("missing DeepSeek date or anchor")
        name = headline_model(title, "DeepSeek") or title
        kind = "版本更新" if re.search(r"\bUpdate\b", title, re.I) else stage(title, "发布")
        yield Release(name, iso(stamp[0]), kind, url + "#" + quote(h["id"]), section_text(h, 3))


def kimi(soup, url):
    headings = soup.select(".vp-doc h2")
    if not headings:
        raise ValueError("missing Kimi dated sections")
    for h in headings:
        title = text(h.select_one(".ignore-header") or h)
        if not re.match(r"(?:Kimi )?K\d", title, re.I):
            continue
        stamp = h.select_one(".wn-date")
        if not stamp or not h.get("id"):
            raise ValueError("missing Kimi release date or anchor")
        body = section_text(h)
        # Explicit model names in the launch paragraph preserve Code,
        # Highspeed, Preview, and other siblings beyond the first 180 chars.
        name = re.sub(r"\s+(?:Series is live|is live)$", "", title, flags=re.I)
        names = [name]
        names += re.findall(r"(?:also launched|also released|introducing)\s+"
                            r"((?:Kimi )?K\d+(?:\.\d+)*(?:-[\w.]+| [A-Z][a-zA-Z0-9]*)*)", body)
        names = sorted({"Kimi " + re.sub(r"^Kimi ", "", n, flags=re.I) for n in names})
        if not names:
            raise ValueError("missing model name in Kimi launch")
        for name in names:
            # Kimi Code access alone does not establish general API availability.
            yield Release(name, english_date(text(stamp)), stage(name, "发布"), url + "#" + quote(h["id"]), body)


def xai(soup, url):
    main = soup.select_one("main")
    if not main or not main.select("h3[id]"):
        raise ValueError("missing xAI release headings")
    # The current year is implicit. Derive it from explicit older year labels
    # and the December->January transition, never from the machine's clock.
    years, year, previous = {}, None, None
    for h in reversed(main.select("h2")):
        label = re.fullmatch(rf"({MONTH})(?: (\d{{4}}))?", text(h))
        if not label:
            continue
        month = datetime.strptime(label[1], "%B").month
        if label[2]:
            year = int(label[2])
        elif year and previous and month < previous:
            year += 1
        if year:
            years[id(h)] = year
        previous = month
    for h in main.select("h3[id]"):
        title = text(h)
        voice = re.fullmatch(r"Grok Voice \d+(?:\.\d+)* is available", title, re.I)
        if not voice and not re.match(r"Grok[- ]\d", title, re.I):
            continue
        if re.search(r"retir|deprecat|\bin the EU\b", title, re.I):
            continue
        month = h.find_previous("h2")
        year = years.get(id(month))
        card = next((p for p in h.parents if p.name == "div" and "grid" in p.get("class", [])), None)
        label = card.find("div", recursive=False) if card else None
        if not year or not label:
            raise ValueError("missing xAI release year/date container")
        stamp = english_date(text(label) + " " + str(year))
        name = re.split(r"\s+(?:is|are|available)\b", title, maxsplit=1, flags=re.I)[0]
        yield Release(name, stamp, stage(title), url + "#" + quote(h["id"]), text(card))


def longcat(soup, url):
    headings = soup.select("main h3[id]")
    if not headings:
        raise ValueError("missing LongCat release headings")
    for h in headings:
        match = re.match(r"(LongCat[-\w.]+)\s*(?:上线|发布)", text(h))
        if not match or not announcement_in_scope(match[1]):
            continue
        day = h.find_previous("h2")
        stamp = DATE.search(text(day)) if day else None
        if not stamp:
            raise ValueError("missing LongCat release date")
        yield Release(match[1], iso(stamp[0]), stage(match[1], "发布"), url + "#" + quote(h["id"]), section_text(h, 3))


def mimo(soup, url):
    headings = soup.select(".mdxContent h2")
    if not headings:
        raise ValueError("missing MiMo release sections")
    for h in headings:
        stamp = DATE.search(text(h))
        if not stamp:
            raise ValueError("missing MiMo release date")
        body = section_text(h)
        names = re.findall(r"\b(mimo-[a-z0-9.-]+)\s*[：:]", body, re.I)
        if not names:
            names = re.findall(r"\b(mimo-[a-z0-9.-]+)\b", text(h), re.I)
        for name in sorted(set(names)):
            if announcement_in_scope(name):
                yield Release(name, iso(stamp[0]), stage(name), url + "#" + quote(h["id"]), body)


def zai(soup, url):
    cards = soup.select("#content .update-container")
    if not cards:
        raise ValueError("missing Z.ai release entries")
    for card in cards:
        stamp = iso(card["id"])
        label = card.select_one("[data-component-part='update-label']")
        body = text(card).removeprefix(text(label) if label else stamp).strip()
        match = re.match(r"(GLM-[\w.-]+)\b", body)
        if match and announcement_in_scope(match[1]):
            yield Release(match[1], stamp, stage(match[1]), url + "#" + stamp, body)


def cohere(soup, url):
    labels = soup.select(".fern-changelog-label")
    if not labels:
        raise ValueError("missing Cohere dated changelog entries")
    for label in labels:
        link = label.select_one("a[href]")
        card = label.parent.parent
        h = card.select_one("h2")
        if not link or not h:
            raise ValueError("missing Cohere date/headline")
        title = re.sub(r"Cohere['’]s\s+", "", text(h))
        name = headline_model(title, "Cohere")
        if name and re.search(r"introduc|announc|releas|available", title, re.I):
            yield Release(name, english_date(text(link)), stage(title), first_party(url, link["href"]), text(card))


def minimax(soup, url):
    cards = soup.select("a[href] article")
    if not cards:
        raise ValueError("missing MiniMax research cards")
    for card in cards:
        h, stamp = card.select_one("h2"), card.select_one("time[datetime]")
        if not h or not stamp:
            raise ValueError("missing MiniMax research title/date")
        title = re.sub(r"^Introducing ", "", text(h))
        name = title.split(":", 1)[0]
        if not re.fullmatch(r"MiniMax[- ](?:M\d|Text-\d)[\w. -]*", name):
            continue
        # Use the publisher's displayed local date, not the previous UTC day.
        day = iso(text(stamp))
        yield Release(name, day, stage(title, "发布"), first_party(url, card.parent["href"]), title)


def doubao(soup, url):
    tables = soup.select("table")
    if not tables:
        raise ValueError("missing Doubao model release tables")
    found = False
    for table in tables:
        h = table.find_previous("h2")
        month = re.match(r"(\d{4})(\d{2})\b", text(h)) if h else None
        if not month:
            continue
        found = True
        # The document supplies month precision. Do not turn a model ID suffix
        # or the page's last-edit date into a fabricated release day.
        stamp = month[1] + "-" + month[2]
        iso(stamp + "-01")
        for row in named_tables(table, ("提供方", "模型 ID", "模型类型", "版本说明")):
            if row["提供方"] != "字节跳动" or row["模型类型"] not in {"深度思考模型", "文本生成模型", "角色模型", "视觉理解模型"}:
                continue
            name = row["模型 ID"]
            if not announcement_in_scope(name):
                continue
            kind = "版本更新" if row["版本说明"] == "更新" else stage(name)
            yield Release(name, stamp, kind, url + "#" + h["id"], row.get("其它说明", name))
    if not found:
        raise ValueError("missing Doubao release month")


MISTRAL_FAMILY = r"(?:mistral|mixtral|magistral|ministral|codestral|devstral|leanstral|mathstral)"
MISTRAL_ID = re.compile(rf"{MISTRAL_FAMILY}(?:-[a-z0-9][a-z0-9.]*)+", re.I)
MODEL_AVAILABILITY = re.compile(r"\b(?:releas(?:e|ed)|availab(?:le|ility)|introduc(?:e|ing)|launch(?:ed|es)?)\b", re.I)


# A release bullet can mention superseded/comparison IDs as well as new
# IDs. Remove only those mentions, not the rest of the release paragraph.
CODE_ID = r"`[\w.-]+`"
REFERENCE_IDS = re.compile(
    rf"\b(?:succeed(?:s|ing)|replac(?:es|ing)|compared (?:to|with)|"
    rf"versus|vs\.?)\s+(?:both\s+)?{CODE_ID}"
    rf"(?:\s*(?:,\s*(?:and\s+)?|\band\s+){CODE_ID})*"
    rf"|{CODE_ID}(?=\s+(?:remains?|(?:is|are) still available)\b)",
    re.I,
)


def without_reference_ids(value):
    # Linked inline IDs are written as [`id`](url) in Gemini release notes.
    value = re.sub(rf"\[({CODE_ID})\]\([^\s)]+\)", r"\1", value)
    return REFERENCE_IDS.sub("", value)


MISTRAL_PREVIEW = re.compile(r"\bin public preview\b", re.I)
MISTRAL_PREVIEW_ROW = re.compile(
    rf"([^(`]+?)\s*\(\s*`({MISTRAL_ID.pattern})`"
    rf"(?:\s*/\s*`{MISTRAL_ID.pattern}`)*\s*\)\s*:",
    re.I,
)
MISTRAL_NON_RELEASE = re.compile(r"will be|coming soon|deprecat|retir", re.I)


def mistral_model_ids(block, title, lead):
    marked = copy(block)
    for code in marked.select("code, [data-code-inline=true]"):
        if code.parent is not None:
            code.replace_with(f"`{text(code)}`")
    candidates = without_reference_ids(text(marked))
    if MODEL_AVAILABILITY.search(lead):
        return set(re.findall(rf"`({MISTRAL_ID.pattern})`", candidates, re.I))

    # In a grouped preview, the availability sentence can be immediately
    # before the list and each row contains one model and its API aliases.
    if block.name != "li" or block.parent.name not in {"ul", "ol"} or not MISTRAL_PREVIEW.search(title):
        return set()
    intro = block.parent.find_previous_sibling()
    if intro and intro.name in {"h2", "h3"}:
        intro = intro.find_previous_sibling()
    row = MISTRAL_PREVIEW_ROW.match(candidates)
    if not row or not intro or intro.name != "p":
        return set()
    intro_text = text(intro)
    name = r"(?<![\w-])" + re.escape(row[1].strip()) + r"(?![\w-])"
    if (MISTRAL_PREVIEW.search(intro_text) and MODEL_AVAILABILITY.search(intro_text)
            and not MISTRAL_NON_RELEASE.search(intro_text)
            and re.search(name, title, re.I) and re.search(name, intro_text, re.I)):
        return {row[2]}  # One model per named row; slash-separated IDs are aliases.
    return set()


MISTRAL_NEW_CARD = re.compile(r"^/resources/release-notes/(\d{4}-\d{2}-\d{2})-[a-z0-9-]+/?$")


def mistral_cards(soup):
    """Read both server-rendered index layouts used during the site migration."""
    cards = soup.select('main a[href^="/resources/release-note/"], main a[href^="/resources/release-notes/"]')
    found = False
    for link in cards:
        href = link["href"]
        if href.startswith("/resources/release-note/"):
            heading, stamp = link.select_one("h3"), link.select_one("time[datetime]")
            if not heading or not stamp:
                raise ValueError("missing Mistral release-note headline/date")
            title, raw_date = text(heading), text(stamp)
            expected = datetime.fromisoformat(stamp["datetime"]).date().isoformat()
            tags = {text(tag).casefold() for tag in stamp.parent.select("span")}
            eligible = not tags.isdisjoint({"what's new", "improvement"})
        elif route := MISTRAL_NEW_CARD.fullmatch(href):
            # The new card's link is an empty overlay; date, labels and
            # title sit next to it. The icon's accessible title isn't a date.
            card = link.parent
            heading = card.select_one(":scope > p.text-body-large")
            stamp = card.select_one(":scope > div > p.text-eyebrow")
            if not heading or not stamp:
                raise ValueError("missing Mistral release-note headline/date")
            title = text(heading)
            raw_date = " ".join(child.strip() for child in stamp.find_all(string=True, recursive=False) if child.strip())
            expected = route[1]
            tags = {text(tag).casefold() for tag in stamp.parent.select("span")}
            # The current design doesn't expose a release type in the DOM.
            # Require a release headline and explicit evidence in the detail.
            eligible = True
        else:
            continue
        found = True
        day = english_date(raw_date)
        if day != expected:
            raise ValueError("inconsistent Mistral release-note dates")
        yield href, title, day, eligible and "models" in tags
    if not found:
        raise ValueError("missing Mistral release-note cards")


def mistral(soup, url, fetch, cutoff):
    """Read dated model cards and take API IDs from their official detail pages."""
    for href, title, day, eligible in mistral_cards(soup):
        if not eligible:
            continue
        if not re.match(rf"{MISTRAL_FAMILY}(?:[- ]|$)", title, re.I) or not (
            MODEL_AVAILABILITY.search(title) or MISTRAL_PREVIEW.search(title)
        ):
            continue
        if not announcement_in_scope(title) or re.search(r"\b(?:moderat\w*|audio|transcri\w*|deprecat\w*|pricing)\b", title, re.I):
            continue
        # The old Markdown source has already done its historical scan. Preserve
        # its checkpoint, and allow same-day entries (the publisher gives no time).
        if cutoff and day < cutoff:
            continue
        target = first_party(url, href)
        response = fetch(target)
        first_party(url, response.url)
        article = BeautifulSoup(response.content, "html.parser").select_one("main article")
        if not article:
            raise ValueError("missing Mistral release-note article")
        for block in article.select("p, li"):
            if block.name == "li" and block.find("p"):
                continue
            lead = text(block)
            if MISTRAL_NON_RELEASE.search(lead):
                continue
            for name in sorted(mistral_model_ids(block, title, lead)):
                if not announcement_in_scope(name):
                    continue
                if re.search(r"audio|video|tts|transcri|moderat|computer-use", name, re.I):
                    continue
                kind = stage(title + " " + lead, "发布" if re.search(r"\breleased?\b", title, re.I) else "开放 API")
                yield Release(name, day, kind, target, lead)


def markdown_releases(raw, url, provider):
    """Official Markdown changelogs with one dated section per publication day."""
    sections = re.split(r"(?m)^## (.+)\s*$", raw)
    if len(sections) < 3 or not re.search(r"(?:Release notes|Changelog)", sections[0], re.I):
        raise ValueError("missing Markdown release sections")
    for heading, body in zip(sections[1::2], sections[2::2]):
        if provider == "Google":
            compact_anchor = re.search(r"\s+\{#([^{}\s]+)\}\s*$", heading)
            label = heading[:compact_anchor.start()] if compact_anchor else heading.split("{%", 1)[0]
            stamp = english_date(label)
            anchor = compact_anchor or re.search(r'id="([^"]+)"', heading)
        else:
            stamp, anchor = iso(heading.strip()), None
        # Only top-level bullets introduce releases. Nested bullets describe
        # parameters, prices, comparisons, or promised future availability.
        for bullet in re.split(r"(?m)^(?:\*|-)[ \t]+", body)[1:]:
            lead = re.split(r"\n(?=\s*[-*]\s)", bullet, maxsplit=1)[0]
            candidates = without_reference_ids(lead)
            if provider == "Google":
                # The Gemini API CLI executable is also typeset as an inline ID.
                names = re.findall(r"`(gemini-(?!api`)[\w.-]+)`", candidates)
            else:
                names = re.findall(r"`((?:mistral|magistral|ministral|codestral|devstral|leanstral)[\w.-]*)`", candidates, re.I)
            if not re.search(r"releas|available|introduc|launch", lead, re.I) or re.search(r"deprecat|retir|price|pricing update|standard pricing|shut down", lead.split("\n", 1)[0], re.I):
                continue
            for name in sorted(set(names)):
                if not announcement_in_scope(name) or re.search(r"embedding|decision|image|video|audio|tts|transcri|robotics|computer-use", name, re.I):
                    continue
                if re.search(r"(?:video|image|music|speech)[ -](?:generation|editing|synthesis)", lead, re.I) and not re.search(r"text generation|language model", lead, re.I):
                    continue
                target = url.removesuffix(".md") + "#" + (anchor[1] if anchor else stamp)
                kind = stage(lead, "发布" if re.search(r"\breleased?\b", lead, re.I) else "开放 API")
                yield Release(name, stamp, kind, target, normalized_text(lead))


PARSERS = {"deepseek": deepseek, "kimi": kimi, "xai": xai,
           "longcat-api": longcat, "mimo-api": mimo, "zai-api": zai, "cohere-api": cohere,
           "minimax-news": minimax, "doubao-api": doubao}

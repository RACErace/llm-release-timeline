"""Read public first-party sources. Every returned item is evidence for a human to check."""

import hashlib
import json
import re
import threading
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit
from xml.etree import ElementTree as ET

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from anthropic_releases import release as anthropic_release
from baidu_releases import read_announcement as baidu_announcement, release_cards as baidu_cards
from inception_releases import model_articles as inception_articles, publication_date as inception_date
from minimax_releases import api_releases as minimax_releases
from model_hubs import MODEL_OVERLAP, huggingface_models, legacy_model, modelscope_models
from model_scope import announcement_in_scope, hub_release_evidence, hub_metadata_in_scope
from publisher_releases import PARSERS as PUBLISHER_PARSERS, thinking_releases
from release_notes import PARSERS as NOTE_PARSERS, markdown_releases, mistral, stage
from release_text import headline_model, normalized_text
from stepfun_releases import api_releases as stepfun_releases

HERE = Path(__file__).resolve().parent
LOCAL = threading.local()
MODEL = re.compile(
    r"\b(?:GPT(?:[- .]?\d|[- ][A-Za-z])|o\d+\b|Claude|Gemini|Gemma|Grok|Qwen|Kimi[- ]?K\d|DeepSeek|Nova|Titan|Olympus|DBRX|Dolly|Jamba|Mercury|tsuzumi|Latam[- ]?GPT|LLMs?\b|(?:language|foundation|reasoning) models?\b)|大模型|语言模型|千问|星火|modelo de lenguaje",
    re.IGNORECASE,
)
LAUNCH = re.compile(
    r"introduc|launch|\breleas|unveil|announc|debut|availab|publish|open[- ](?:weight|sourc)|new model|发布|上线|推出|开放|升级|lanzamiento|lanzamos|\bpresenta(?:n|mos)?\b",
    re.IGNORECASE,
)
RETIRED = re.compile(
    r"deprecat|retir(?:e|ed|ement)|end of life|shut(?:ting)? down|price only|下线|下架",
    re.IGNORECASE,
)
# Muse is also the name of an app, a coding client and several media models.
META_MODEL = re.compile(
    r"\b(?:Llama|Muse\s+(?!(?:Code|Image|Video|Voice|Models?)\b)[A-Z][\w-]*)\b"
)


def key(*parts):
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:32]


def clean(value):
    return normalized_text(value)


def plain(markup):
    if "<" not in markup:
        return clean(markup)
    return clean(BeautifulSoup(markup, "html.parser").get_text(" ", strip=True))


def utc_date(value):
    if not value:
        return ""
    try:
        d = datetime.fromisoformat(value)
    except ValueError:
        try:
            d = parsedate_to_datetime(value)
        except (ValueError, TypeError):
            return ""
    return d.date().isoformat()


def request(method, url, **kwargs):
    if not hasattr(LOCAL, "session"):
        session = requests.Session()
        session.headers["User-Agent"] = (
            "ModelReleaseAtlas/1.0 (+https://github.com/RACErace/llm-release-timeline)"
        )
        retries = Retry(
            total=2,
            backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            raise_on_status=False,
            respect_retry_after_header=False,
        )
        session.mount("https://", HTTPAdapter(max_retries=retries))
        LOCAL.session = session
    response = LOCAL.session.request(method, url, timeout=(8, 22), **kwargs)
    response.raise_for_status()
    return response


def get(url, **kwargs):
    return request("GET", url, **kwargs)


def registry():
    cfg = json.loads((HERE / "sources.json").read_text("utf-8"))
    result = []
    for channel in ("huggingface", "modelscope"):
        for org, owner in cfg[channel].items():
            result.append(
                {
                    "id": channel + ":" + owner,
                    "channel": channel,
                    "org": org,
                    "owner": owner,
                }
            )
    for channel in ("feeds", "pages"):
        result.extend(dict(s, channel=channel) for s in cfg[channel])
    return result


def signal(source, identity, name, url, kind, date="", excerpt="", *, model=""):
    if urlsplit(url).scheme not in {"http", "https"} or not name:
        raise ValueError("source returned an invalid title or URL")
    return {
        "id": key(source["id"], identity),
        "org": source["org"],
        "name": clean(name)[:180],
        "kind": kind,
        "date": date,
        "url": url,
        "source": source["id"],
        "excerpt": clean(excerpt)[:360],
        "model": model,
    }


def guess_kind(text):
    if re.search(r"open[- ]weights?|开放权重", text, re.IGNORECASE):
        return "开放权重"
    if re.search(r"preview|beta|预览|公测", text, re.IGNORECASE):
        return "预览"
    if re.search(r"API|接口上线", text, re.IGNORECASE):
        return "开放 API"
    if re.search(r"\bupdate[d]?\b|升级", text, re.IGNORECASE):
        return "版本更新"
    return "发布"


def feed_content(node, name):
    """Read feed content, not similarly named image/media metadata."""
    element = node.find(name)
    if element is None:
        for namespace in ("http://www.w3.org/2005/Atom", "http://purl.org/rss/1.0/"):
            element = node.find("{" + namespace + "}" + name)
            if element is not None:
                break
    if element is None:
        return ""
    if len(element):  # Atom may carry an XHTML subtree rather than escaped HTML.
        element = deepcopy(element)
        for child in element.iter():
            child.tag = child.tag.rsplit("}", 1)[-1]
        return ET.tostring(element, encoding="unicode")
    return element.text or ""


def feed_items(source, raw):
    root = ET.fromstring(raw)
    if root.tag.rsplit("}", 1)[-1] not in {"rss", "RDF", "feed"}:
        raise ValueError("expected an RSS or Atom feed")
    items = root.findall(".//{*}item") + root.findall("{*}entry")
    for node in items:
        links = node.findall("{*}link")
        link = next((n for n in links if n.get("rel", "alternate") == "alternate"), None)
        url = (link.get("href") or link.text or "") if link is not None else ""
        title = clean(node.findtext("{*}title", ""))
        date = utc_date(
            next(
                (
                    node.findtext("{*}" + k)
                    for k in ("published", "pubDate", "date", "updated")
                    if node.findtext("{*}" + k)
                ),
                "",
            )
        )
        body = next((value for k in ("content", "description", "summary")
                     if (value := feed_content(node, k))), "")
        segments = [title]
        if source["id"] in {"claude", "vertex"}:
            doc = BeautifulSoup(body, "html.parser")
            segments = [
                plain(n.get_text(" ", strip=True))
                for n in doc.select("li, p")
                if not n.find_parent("li")
            ]
        if source["id"] == "claude":
            for part in segments or [plain(body), title]:
                if launch := anthropic_release(part):
                    name, kind = launch
                    if not date:
                        raise ValueError("missing feed publication date: " + url)
                    ref = "|".join((url, part, date, kind))
                    yield signal(source, ref, name or part, url, kind, date, part, model=name)
            continue
        brief = plain(body)[:650] if len(segments) == 1 and segments[0] == title else ""
        for part in segments:
            text = clean(part + " " + brief)
            if not MODEL.search(text) or (
                source.get("include")
                and not re.search(source["include"], text, re.IGNORECASE)
            ):
                continue
            if RETIRED.search(part) or not LAUNCH.search(text):
                continue
            if re.search(r"available in (?:AWS|Azure|the .+ region)", part, re.I):
                continue
            if re.search(r"(?:video|image|music|speech)[ -](?:generation|editing|synthesis)", text, re.I) and not re.search(r"text generation|language model", text, re.I):
                continue
            if source["id"] == "vertex" and not re.search(
                r"(?:launch|releas|introduc|announc)\w*\s+(?:the\s+)?(?:Claude|Gemini|Gemma)\b|"
                r"\b(?:Claude (?:Opus|Haiku|Sonnet|Fable)|Gemini|Gemma)\b[^.!?]{0,60}\b(?:available|launched|released|rollout)",
                part,
                re.IGNORECASE,
            ):
                continue
            kind = guess_kind(part)
            if not date:
                raise ValueError("missing feed publication date: " + url)
            # Full text, date and stage distinguish edits to a stable URL and
            # separate entries sharing a long introduction in daily notes.
            ref = "|".join((url, part, date, kind))
            yield signal(source, ref, part, url, kind, date, text,
                         model=headline_model(part, source["org"]))


def meta_research_items(source, soup):
    cards = soup.select("article a[href*='/blog/']")
    if not cards:
        raise ValueError("missing Meta AI Research blog cards")
    # An article may link to the same post through its thumbnail or badge
    # as well as its dated heading. Only parse the heading links, but do
    # not silently accept a post whose article has no corresponding heading.
    articles = {}
    for card in cards:
        link = urlsplit(urljoin(source["url"], card["href"]))
        if link.scheme != "https" or link.netloc not in {
            "research.meta.ai",
            "ai.meta.com",
        }:
            continue
        link = link._replace(query="", fragment="")
        target = (id(card.find_parent("article")), link.geturl().rstrip("/"))
        entries = articles.setdefault(target, [])
        heading = card.select_one("h2, h3")
        if heading:
            entries.append((card, link, heading))
    if any(not entries for entries in articles.values()):
        raise ValueError("missing Meta AI Research article heading")
    for card, link, heading in (entry for entries in articles.values() for entry in entries):
        title = clean(heading.get_text(" ", strip=True))
        if not META_MODEL.search(title) or RETIRED.search(title):
            continue
        model = headline_model(title, source["org"])
        # Version announcements may use "Model X.Y: Subtitle" without a
        # launch verb. Require the canonical article slug to match the full
        # version so reviews, pricing notes and app updates do not qualify.
        version_headline = (
            ":" in title
            and title.split(":", 1)[0].strip().casefold() == model.casefold()
            and re.fullmatch(r"(?:Muse|Llama) [a-z][\w -]* \d+(?:\.\d+)+", model, re.I)
            and link.path.rstrip("/").split("/")[-1]
            == re.sub(r"[ .]+", "-", model.casefold())
        )
        if not (
            LAUNCH.search(title)
            or re.match(r"^(?:Muse|Llama)\b[^:]+:.*\bmodel\b", title, re.I)
            or version_headline
        ):
            continue
        stamp = card.select_one("time[datetime]")
        date = utc_date(stamp["datetime"]) if stamp else ""
        if not date:
            raise ValueError("missing Meta AI Research publication date: " + link.path)
        url = link.geturl()
        kind = guess_kind(title.replace("‑", "-"))
        identity = "|".join((url.rstrip("/"), model or title, date, kind))
        yield signal(source, identity, title, url, kind, date, title, model=model)


def page_items(source, raw, seen=None, *, since=None):
    api_tables = {"stepfun-api": stepfun_releases, "minimax-api": minimax_releases}
    if source["id"] in api_tables:
        markdown = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        for ident, release in api_tables[source["id"]](markdown, source["url"]):
            yield signal(source, ident, release.name, release.url, release.kind,
                         release.date, release.excerpt, model=release.name)
        return
    if source.get("format") == "markdown":
        raw = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        for release in markdown_releases(raw, source["url"], source["org"]):
            identity = "|".join((release.name.casefold(), release.date, release.kind))
            yield signal(source, identity, release.name, release.url, release.kind,
                         release.date, release.excerpt, model=release.name)
        return
    soup = BeautifulSoup(raw, "html.parser")
    if source["id"] == "mercury":
        for model, title, url in inception_articles(soup, source["url"], get):
            kind = stage(title, "发布")
            # A post keeps its identity if the publisher later adds a date.
            identity = "|".join((url, model.casefold(), kind))
            if seen and key(source["id"], identity) in seen:
                continue
            date = inception_date(get(url), url, title)
            yield signal(source, identity, model, url, kind, date, title, model=model)
        return
    parsers = PUBLISHER_PARSERS | NOTE_PARSERS
    if source["id"] in parsers or source["id"] in {"thinking-news", "mistral-api"}:
        if source["id"] == "mistral-api":
            cutoff = (datetime.fromisoformat(since).date() if since else
                      datetime.now(UTC).date() - timedelta(days=source["bootstrap_days"]))
            releases = mistral(soup, source["url"], get, cutoff.isoformat())
        elif source["id"] == "thinking-news":
            releases = thinking_releases(soup, source["url"], get)
        else:
            releases = parsers[source["id"]](soup, source["url"])
        for release in releases:
            identity = "|".join((release.name.casefold(), release.date, release.kind))
            if release.kind == "版本更新" and len(release.date) < 10:
                identity += "|" + clean(release.excerpt)
            yield signal(source, identity, release.name, release.url, release.kind,
                         release.date, release.excerpt, model=release.name)
        return
    if source["id"] == "baidu-news":
        for model, title, url, date in baidu_cards(soup, source["url"]):
            identity = url.rstrip("/") + "|" + date
            if seen and key(source["id"], identity) in seen:
                continue
            announcement = baidu_announcement(get(url), model, title, date)
            if announcement:
                kind, intro = announcement
                yield signal(source, identity, model, url, kind, date, intro, model=model)
        return
    if source["id"] == "claude-news":
        cards = soup.select("li[data-listing-row]")
        if not cards:
            raise ValueError("missing Anthropic newsroom article list")
        for card in cards:
            heading = card.select_one("a[href] h3")
            if not heading:
                raise ValueError("missing Anthropic newsroom headline")
            title = clean(heading.get_text(" ", strip=True))
            if launch := anthropic_release(title):
                name, kind = launch
                url = urljoin(source["url"], heading.find_parent("a")["href"])
                if urlsplit(url).hostname not in {"anthropic.com", "www.anthropic.com"}:
                    continue
                stamp = card.find("time")
                if not stamp:
                    raise ValueError("missing Anthropic newsroom publication date: " + url)
                date = (
                    utc_date(stamp["datetime"]) if stamp.get("datetime")
                    else datetime.strptime(stamp.get_text(strip=True), "%b %d, %Y").date().isoformat()
                )
                if not date:
                    raise ValueError("invalid Anthropic newsroom publication date: " + url)
                identity = "|".join((url.rstrip("/"), name or title, date, kind))
                yield signal(source, identity, name or title, url, kind, date, title, model=name)
        return
    if source["id"] == "meta-research":
        yield from meta_research_items(source, soup)
        return
    nodes = soup.select(source["select"])
    if not nodes:
        raise ValueError("missing expected page section: " + source["select"])
    for node in nodes:
        title = clean(node.get_text(" ", strip=True))
        if not re.search(source["include"], title, re.IGNORECASE) or (
            source["id"] != "spark" and RETIRED.search(title)
        ):
            continue
        section = (
            node if node.has_attr("id") else node.find_previous(["h2", "h3"], id=True)
        )
        url = source["url"]
        if node.name == "a":
            url = urljoin(url, node.get("href", ""))
        elif section:
            url += "#" + quote(section["id"])
        date = ""
        if source["id"] == "deepseek":
            heading = node.find_previous("h2")
            stamp = re.search(r"\d{4}-\d\d-\d\d", heading.get_text() if heading else "")
            date = stamp[0] if stamp else ""
        identity = url if node.name == "a" else url + "|" + title
        yield signal(
            source,
            identity,
            title,
            url,
            source.get("kind") or guess_kind(title),
            date,
            title,
        )


WEIGHT_FILE = re.compile(
    r"(?:\.safetensors|pytorch_model[^/]*\.bin|consolidated[^/]*\.pth)$",
    re.IGNORECASE,
)
HF_REVISION = re.compile(r"[a-f0-9]{40}")


def hf_weight_files(row):
    return {
        name
        for f in (row.get("siblings") or ())
        if (name := f["rfilename"]) and WEIGHT_FILE.search(name)
        and "adapter" not in name.lower()
    }


def hf_recent_weight_evidence(row, item, source, since, seen):
    """Do not treat a newly seen repo modification as a new weights release."""
    cutoff = datetime.fromisoformat(since) - MODEL_OVERLAP
    created = row.get("createdAt")
    if created and datetime.fromisoformat(created) >= cutoff:
        return True
    if item["kind"] == "开放权重" and key(source["id"], row["id"] + "|受限开放") in (seen or ()):
        return True

    # Old shells can still launch today. Compare to the immutable revision just
    # before the overlap window, never to a commit title or its last-edit date.
    # If no older snapshot can be proved, leave the event to official news or
    # manual review instead of reporting an unverified fresh upload.
    revision = row.get("sha", "")
    if not isinstance(revision, str) or not HF_REVISION.fullmatch(revision):
        return False
    base = "https://huggingface.co/api/models/" + quote(row["id"], safe="/")
    try:
        commits = get(f"{base}/commits/{revision}").json()
        if not isinstance(commits, list) or not commits or commits[0]["id"] != revision:
            raise ValueError("unexpected Hugging Face revision history")
        prior = next((c["id"] for c in commits if datetime.fromisoformat(c["date"]) < cutoff), None)
        if prior is None:
            return False
        if not HF_REVISION.fullmatch(prior):
            raise ValueError("invalid Hugging Face historical revision")
        old = get(f"{base}/revision/{prior}").json()
        if old.get("sha") != prior or not isinstance(old.get("siblings"), list):
            raise ValueError("unexpected Hugging Face historical file list")
        return not hf_weight_files(old)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code in {401, 403, 404}:
            return False
        raise


def hub_signal(source, row):
    hf = source["channel"] == "huggingface"
    repo = row["id"]
    if repo.split("/", 1)[0].casefold() != source["owner"].casefold():
        raise ValueError("upstream returned a different organization: " + repo)
    name = repo.split("/", 1)[1]
    tags = set(row.get("tags") or [])
    if not hub_metadata_in_scope(row):
        return None
    if hf:
        if not hf_weight_files(row):
            return None
    elif "library:safetensors" not in tags and not row.get("params"):
        return None
    kind = "受限开放" if row.get("gated") else "开放权重"
    link = (
        "https://huggingface.co/" if hf else "https://modelscope.cn/models/"
    ) + quote(repo, safe="/-_.")
    return signal(
        source,
        repo + "|" + kind,
        name,
        link,
        kind,
        excerpt="官方模型库中的权重或权重元数据。请核实首次对外开放的日期与范围。",
        model=name,
    )


def model_card(source, row):
    repo = quote(row["id"], safe="/")
    if source["channel"] == "huggingface":
        url = "https://huggingface.co/" + repo
        if row.get("gated"):
            doc = BeautifulSoup(get(url).content, "html.parser").select_one(".model-card-content")
            return doc.get_text("\n", strip=True) if doc else ""
        revision = quote(row.get("sha") or "main", safe="")
        card_url = f"{url}/raw/{revision}/README.md"
    else:
        card_url = f"https://modelscope.cn/models/{repo}/resolve/master/README.md"
    try:
        return get(card_url).content.decode("utf-8", errors="replace")
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code in {401, 403, 404}:
            return ""
        raise


def verify_hub_item(source, row, item):
    card = model_card(source, row)
    # The public HF listing omits config. Only resolve a named weights claim,
    # and verify its architecture and lineage against the exact card revision.
    if (source["channel"] == "huggingface" and not row.get("gated") and "config" not in row
            and HF_REVISION.fullmatch(row.get("sha") or "")
            and re.search(r"\bwe release\s+" + re.escape(item["model"]) + r",\s+with model weights\b", card, re.I)):
        base = "https://huggingface.co/api/models/" + quote(row["id"])
        detail = get(f"{base}/revision/{row['sha']}").json()
        if detail.get("sha") != row["sha"] or detail.get("id") != row["id"]:
            raise ValueError("unexpected Hugging Face model revision")
        if not hub_metadata_in_scope(detail):
            return None
        row = detail
    evidence = hub_release_evidence(row, card)
    if not evidence:
        return None
    item["base_evidence"] = clean(evidence)
    item["excerpt"] = "发布方提供的基座或官方版本依据：" + item["base_evidence"]
    return item


def lookup_hub_model(repo, channel):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("请填写官方模型仓标识，例如 组织/模型")
    source = next(
        (
            s
            for s in registry()
            if s["channel"] == channel
            and s["owner"].casefold() == repo.split("/")[0].casefold()
        ),
        None,
    )
    if not source:
        raise ValueError("该发布方不在官方模型库清单内")
    if channel == "huggingface":
        row = get("https://huggingface.co/api/models/" + quote(repo)).json()
    else:
        payload = get("https://modelscope.cn/api/v1/models/" + quote(repo)).json()
        row = legacy_model(payload["Data"])
    if row["id"].casefold() != repo.casefold():
        raise ValueError("模型仓返回的模型标识与请求不一致")
    item = hub_signal(source, row)
    return verify_hub_item(source, row, item) if item else None


def checked_model(repo):
    item = lookup_hub_model(repo, "huggingface")
    if not item:
        raise ValueError("该仓库缺少语言基模型或原开发方官方版本的权重及发布依据")
    return item


def hub_items(source, since, seen):
    listing = (
        huggingface_models if source["channel"] == "huggingface" else modelscope_models
    )
    for row, updated in listing(source["owner"], since, request):
        item = hub_signal(source, row)
        if not item or (seen is not None and item["id"] in seen):
            continue
        if since and source["channel"] == "huggingface" and not hf_recent_weight_evidence(
            row, item, source, since, seen
        ):
            continue
        # The first scan only establishes an ID baseline. Verify previously
        # unseen listings against the publisher's card before queueing them.
        if (since or seen is None) and not verify_hub_item(source, row, item):
            continue
        item["upstream_updated"] = updated
        yield item


def read_source(source, since, seen=None):
    if source["channel"] in {"huggingface", "modelscope"}:
        rows = hub_items(source, since, seen)
    else:
        response = get(source["url"])
        rows = (
            feed_items(source, response.content)
            if source["channel"] == "feeds"
            else page_items(source, response.content, seen, since=since)
        )
    return {r["id"]: r for r in rows if announcement_in_scope(r.get("model") or r["name"], r["url"])}

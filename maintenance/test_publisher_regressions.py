"""Small excerpts of publisher formats observed in the December 2026 audit."""

import unittest
from unittest.mock import Mock, patch

import collector
import sources
from model_scope import hub_release_evidence


def source(name):
    return next(s for s in sources.registry() if s["id"] == name)


def read(name, content):
    with patch.object(sources, "get", return_value=Mock(content=content.encode())):
        return list(sources.read_source(source(name), None).values())


class PublisherRegressions(unittest.TestCase):
    def test_ant_ling_changelog_keeps_only_dated_model_launches(self):
        html = """<main><div><time>2026 年 12 月 26 日</time><div>Ling-3.3-flash</div>
        <ul><li>开源并上线 <a>Ling-3.3-flash</a> 。可通过 Chat Completions 调用。</li></ul></div>
        <div><time>2026 年 11 月 24 日</time><ul><li>开源发布 Ling-3.2-air。</li></ul></div>
        <div><time>2026 年 11 月 5 日</time><ul>
        <li>上线原生多模态模型 Ling-3.2-flash，兼容 OpenAI 及 Anthropic 协议进行 API 调用。</li>
        <li>上线图像生成模型 Ming-Image-0.1-Design，支持 API 调用。</li>
        <li>即将上线 Ling-3.4-flash API。</li><li>上线 Ling-3.1 API 限时优惠。</li>
        <li>为 Ling-3.2-flash API 新增联网搜索。</li></ul></div></main>
        <footer><time>Last updated on December 26, 2026</time></footer>"""
        items = read("ant-ling", html)
        self.assertEqual([(r["date"], r["model"], r["kind"]) for r in items], [
            ("2026-12-26", "Ling-3.3-flash", "开放权重"),
            ("2026-11-24", "Ling-3.2-air", "开放权重"),
            ("2026-11-05", "Ling-3.2-flash", "开放 API"),
        ])
        for malformed in ("<main></main>", html.replace("11 月 5 日", "11 月 ? 日"),
                          html.replace("<ul>", "<ol>").replace("</ul>", "</ol>")):
            with self.assertRaises(ValueError):
                read("ant-ling", malformed)

    def test_tokenhub_upgrades_target_only(self):
        html = """<table><tr><th>动态名称</th><th>动态描述</th><th>发布时间</th></tr>
        <tr><td>模型升级</td><td>Hy4 flash 已升级为 Hy4.1 flash，原调用 model 参数不变。</td>
        <td>2026-12-24</td></tr></table>"""
        items = read("tencent-tokenhub", html)
        self.assertEqual([(r["date"], r["model"], r["kind"]) for r in items],
                         [("2026-12-24", "Hy4.1 flash", "版本更新")])
        for target in ("Hy3D 3.6", "DeepSeek-V4.1", "Hy4.1 flash Pro", "Hy4 flash"):
            self.assertFalse(read("tencent-tokenhub", html.replace("Hy4.1 flash", target)))
        self.assertFalse(read("tencent-tokenhub", html.replace("已升级为", "将升级为")))

    def test_zai_moved_article_keeps_identity(self):
        slug = "fdbcf670-a0a2-4aed-8e9b-7f1ccca63027"
        html = f"""<article class="blog-card"><h2><a class="blog-card__link"
        href="/en/blog/model/{slug}/">Meet GLM-5.4 in AutoClaw.</a></h2>
        <p class="blog-card__excerpt">GLM-5.4, the latest flagship model, is now
        integrated into AutoClaw and supports use via the GLM Coding Plan.</p>
        <time datetime="2026-11-23"></time></article>"""
        item, = read("zai-autoclaw-models", html)
        old, = read("zai-autoclaw-models", html.replace(slug, "GLM-5.4"))
        self.assertEqual((item["id"], item["model"], item["date"], item["kind"]),
                         (old["id"], "GLM-5.4", "2026-11-23", "受限开放"))
        self.assertIn(slug, item["url"])
        for title in ("Meet GLM-5.3", "Meet GLM-5.4-FlashX-Legal", "Meet AutoClaw"):
            self.assertFalse(read("zai-autoclaw-models", html.replace("Meet GLM-5.4", title)))
        self.assertFalse(read("zai-autoclaw-models", html.replace("GLM Coding Plan", "AutoClaw")))

    def test_bailian_multiple_headings_do_not_share_evidence(self):
        html = """<div class="rkb-update" id="region-1-2026-12-07-omni-flash">
        <div class="rkb-update-meta"><h3>2026-12-07</h3></div><div class="rkb-update-body">
        <h4>qwen3.8-omni-flash</h4><p>全模态</p><hr/>
        <h4>qwen4-max</h4><p><a href="/zh/model-studio/qwen4-max">qwen4-max</a></p><hr/>
        <h4>qwen-image-3.0</h4><p>图片生成</p><hr/><h4>deepseek-v4.1-flash-1017</h4></div></div>"""
        items = read("bailian-releases", html)
        self.assertEqual([r["model"] for r in items], ["qwen3.8-omni-flash", "qwen4-max"])
        self.assertNotIn("qwen4-max", items[0]["excerpt"])
        self.assertNotIn("图片生成", items[1]["excerpt"])
        self.assertTrue(items[1]["url"].endswith("/qwen4-max"))
        self.assertEqual(items[1]["date"], "2026-12-07")

    def test_gemini_cli_beta_is_not_a_model(self):
        md = """# Release notes
## October 27, 2026 {#10-27-2026}
* **Gemini API CLI (`gemini-api`) beta**: Released the Gemini API CLI.
## October 13, 2026 {#10-13-2026}
* Released Gemini 4 Argon (`gemini-4-argon`).
"""
        self.assertEqual([r["model"] for r in read("gemini-api", md)], ["gemini-4-argon"])

    def test_xai_voice_conversation_is_not_transcription(self):
        html = """<main><h2>October</h2><div class="grid"><div>October 14</div><div>
        <h3 id="voice">Grok Voice 3.0 is available</h3><p>Available with Speech to Speech.</p>
        <h3 id="old">Grok Voice 2.0 deprecation</h3></div></div>
        <h2>September</h2><div class="grid"><div>September 17</div>
        <h3 id="transcribe">Grok Voice Transcribe 2.0</h3></div><h2>December 2025</h2></main>"""
        items = read("xai", html)
        self.assertEqual([(r["model"], r["date"], r["kind"]) for r in items],
                         [("Grok Voice 3.0", "2026-10-14", "开放 API")])

    def test_kimi_code_launch_does_not_establish_general_api_access(self):
        html = """<div class="vp-doc"><h2 id="k3-2-flash-is-live-december-21-2026">
        <span class="ignore-header">K3.2 Flash is live</span><span class="wn-date">December 21, 2026</span>
        </h2><p>K3.2 Flash is now available in Kimi Code.</p></div>"""
        row, = read("kimi", html)
        self.assertEqual((row["model"], row["kind"]), ("Kimi K3.2 Flash", "发布"))
        preview, = read("kimi", html.replace("K3.2 Flash", "K2.8 Preview"))
        self.assertEqual(preview["kind"], "预览")

    def test_prerelease_evaluation_is_not_a_launch(self):
        xml = """<rss><channel><item><title>Hebbia sees improvements in financial research with GPT-6 Astra</title>
        <description>Its prerelease evaluations found gains in source coverage and presentation quality.</description>
        <link>https://openai.com/business/customer-stories/hebbia</link>
        <pubDate>2026-11-20</pubDate></item></channel></rss>"""
        self.assertFalse(read("openai", xml))

    def test_same_month_increment_survives_a_catalogued_update(self):
        html = """<h2 id="202608">202608</h2><table><tr><th>提供方</th><th>模型 ID</th>
        <th>模型类型</th><th>版本说明</th><th>其它说明</th></tr>"""
        for note in ("通用综合能力全面提升", "进一步强化从需求理解、信息检索到工具执行和结果输出的完整 Agent 任务链路"):
            html += ("<tr><td>字节跳动</td><td>doubao-seed-evolving</td><td>深度思考模型</td>"
                     f"<td>更新</td><td>{note}</td></tr>")
        first, second = read("doubao-api", html + "</table>")
        src = source("doubao-api")
        records = [dict(org=first["org"], name=first["model"], kind=first["kind"],
                        url=first["url"], date="2026-08", note="通用能力更新")]
        state = dict(sources={}, pending={})
        self.assertEqual(collector.accept_snapshot(state, src, {first["id"]: first}, "2026-08-21", records), 0)
        # Replacing a single row's wording is not evidence of a second release.
        edited = dict(sources=state["sources"].copy(), pending={})
        self.assertEqual(collector.accept_snapshot(edited, src, {second["id"]: second}, "2026-08-22", records), 0)
        snapshot = {r["id"]: r for r in (first, second)}
        self.assertEqual(collector.accept_snapshot(state, src, snapshot, "2026-08-22", records), 1)
        self.assertEqual(collector.accept_snapshot(state, src, snapshot, "2026-08-23", records), 0)
        self.assertEqual(list(state["pending"]), [collector.event_id(second)])

    def test_publisher_release_and_deployment_commands_have_different_subjects(self):
        row = dict(id="sensenova/SenseNova-Loop-9B", pipeline_tag="image-text-to-text",
                   config={"architectures": ["SenseNovaLoopForConditionalGeneration"]})
        card = ("We release SenseNova-Loop-9B, with model weights and code available to the community.\n\n"
                "The following commands are adapted from the Preview deployment examples.")
        self.assertTrue(hub_release_evidence(row, card))
        self.assertFalse(hub_release_evidence(row, card.replace("9B,", "9B-Preview,")))
        self.assertFalse(hub_release_evidence(row, card + " The model is adapted from Qwen3.5."))
        self.assertFalse(hub_release_evidence(dict(row, id="other/SenseNova-Loop-9B"), card))

    def test_listing_without_config_checks_same_revision_before_accepting(self):
        src = source("huggingface:sensenova")
        row = dict(id="sensenova/SenseNova-Loop-9B", pipeline_tag="image-text-to-text",
                   sha="41c08672748e9f4ec1db9782f846caec6e0cf39a", siblings=[dict(rfilename="model.safetensors")])
        card = "We release SenseNova-Loop-9B, with model weights and code available to the community."
        detail = dict(row, config={"architectures": ["SenseNovaLoopForConditionalGeneration"]})
        with patch.object(sources, "model_card", return_value=card), patch.object(sources, "get") as get:
            get.return_value.json.return_value = detail
            self.assertIsNotNone(sources.verify_hub_item(src, row, sources.hub_signal(src, row)))
            get.assert_called_once_with("https://huggingface.co/api/models/" + row["id"] + "/revision/" + row["sha"])
            get.return_value.json.return_value = dict(detail, tags=["base_model:finetune:Qwen/Qwen3.5"])
            self.assertIsNone(sources.verify_hub_item(src, row, sources.hub_signal(src, row)))
            get.return_value.json.return_value = dict(detail, sha="0" * 40)
            with self.assertRaises(ValueError):
                sources.verify_hub_item(src, row, sources.hub_signal(src, row))

    def test_qwen_duplex_models_exclude_transcription_and_synthesis(self):
        html = """<div class="rkb-update" id="region-0-2026-11-23-qwen-audio-3.1-live">
        <div class="rkb-update-meta"><h3>2026-11-23</h3></div><div class="rkb-update-body">
        <h4>qwen-audio-3.1-live</h4><p>实时语音对话</p><hr/>
        <h4>qwen-audio-3.1-captioner</h4><p>音频打标</p>
        <h4>qwen-voice-design</h4><div class="rkb-update-tags"><span>语音合成</span></div>
        <h4>qwen3-omni-30b-a3b-captioner</h4><div class="rkb-update-tags"><span>语音识别</span></div>
        <h4>qwen-audio-3.1-tts-plus</h4><p>语音合成</p></div></div>"""
        for name in ("qwen-audio-3.1-live", "qwen-audio-3.1-realtime-flash"):
            items = read("bailian-releases", html.replace("qwen-audio-3.1-live", name))
            self.assertEqual([r["model"] for r in items], [name])

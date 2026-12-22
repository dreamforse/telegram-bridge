# -*- coding: utf-8 -*-
"""Tests for telegram_mirror.py — zero network (socket guard), stdlib unittest."""
import contextlib
import importlib.util
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HOOKS = os.path.dirname(os.path.abspath(__file__))
# the module takes its paths from the home folder at import: keep the real one out of the tests
os.environ["USERPROFILE"] = os.environ["HOME"] = tempfile.mkdtemp(prefix="tm_home_")

if "telegram_mirror" in sys.modules:
    tm = sys.modules["telegram_mirror"]
else:
    _spec = importlib.util.spec_from_file_location(
        "telegram_mirror", os.path.join(HOOKS, "telegram_mirror.py"))
    tm = importlib.util.module_from_spec(_spec)
    sys.modules["telegram_mirror"] = tm
    _spec.loader.exec_module(tm)

# --- socket guard: no test may open a network connection.
# Installed AFTER importing the module under test (ssl subclasses
# socket.socket at import time; guarding first breaks the import).
import socket as _socket


def _blocked(*a, **k):
    raise AssertionError("network call attempted in tests")


_socket.socket = _blocked
_socket.create_connection = _blocked

FAKE_TOKEN = "1234567890:FAKEFAKEFAKEtokenvalueXYZ"


# --- HTML validator (spec §15.4) --------------------------------------------
ALLOWED_TAGS = {"b", "strong", "i", "em", "u", "ins", "s", "strike", "del",
                "tg-spoiler", "pre", "code", "blockquote", "span", "a"}
INLINE_STYLE = {"b", "strong", "i", "em", "u", "ins", "s", "strike", "del",
                "tg-spoiler", "span", "a"}
TAG_RE = re.compile(r"<[^>]*>")
BARE_AMP_RE = re.compile(r"&(?!(?:amp|lt|gt|quot|#\d+|#x[0-9a-fA-F]+);)")


def validate_html(html):
    errors = []
    if BARE_AMP_RE.search(html):
        errors.append("bare & entity")
    stack = []
    pos = 0
    for m in TAG_RE.finditer(html):
        between = html[pos:m.start()]
        if "<" in between or ">" in between:
            errors.append("unescaped <> outside tags near %r" % between[:40])
        pos = m.end()
        tag = m.group(0)
        tmch = re.match(r"^</?([a-zA-Z-]+)((?:\s[^>]*)?)>$", tag)
        if not tmch:
            errors.append("malformed tag %r" % tag)
            continue
        name = tmch.group(1).lower()
        attrs = tmch.group(2).strip()
        if tag.startswith("</"):
            if attrs:
                errors.append("attrs on closing tag %r" % tag)
            if not stack or stack[-1][0] != name:
                errors.append("mismatched close %r stack=%r"
                              % (tag, [s[0] for s in stack]))
                if stack:
                    stack.pop()
            else:
                stack.pop()
            continue
        names = [s[0] for s in stack]
        if name not in ALLOWED_TAGS:
            errors.append("illegal tag %r" % tag)
        if attrs:
            if name == "a":
                if not re.fullmatch(r'href="[^"]*"', attrs):
                    errors.append("bad <a> attrs %r" % tag)
            elif name == "span":
                if attrs != 'class="tg-spoiler"':
                    errors.append("bad <span> attrs %r" % tag)
            elif name == "code":
                if not re.fullmatch(
                        r'class="language-[a-z0-9_+#.\-]+"', attrs):
                    errors.append("bad <code> attrs %r" % tag)
                if not (stack and stack[-1][0] == "pre"):
                    errors.append("<code class> not directly inside <pre>")
            elif name == "blockquote":
                if attrs != "expandable":
                    errors.append("bad <blockquote> attrs %r" % tag)
            else:
                errors.append("attrs not allowed on %r" % tag)
        elif name == "span":
            errors.append('<span> without class="tg-spoiler"')
        if "code" in names:
            errors.append("tag %r nested inside <code>" % tag)
        if "pre" in names and not (name == "code" and stack
                                   and stack[-1][0] == "pre"):
            errors.append("tag %r nested inside <pre>" % tag)
        if name in ("code", "pre") and any(x in INLINE_STYLE for x in names):
            errors.append("%r inside inline style %r" % (name, names))
        if name == "blockquote" and "blockquote" in names:
            errors.append("nested blockquote")
        stack.append((name, attrs))
    tail = html[pos:]
    if "<" in tail or ">" in tail:
        errors.append("unescaped <> at end")
    if stack:
        errors.append("unclosed tags %r" % [s[0] for s in stack])
    return errors


def render(md):
    return "\n\n".join(b.html for b in tm.md_to_blocks(md))


def norm_ws(s):
    return "".join(s.split())


SUFFIX_RE = re.compile(r"\n\n<i>\(\d+/\d+\)</i>$")


class Base(unittest.TestCase):
    def assertValid(self, html):
        errs = validate_html(html)
        self.assertEqual(errs, [], "validator errors for %r" % html[:200])

    def assertValidRender(self, md):
        html = render(md)
        self.assertValid(html)
        return html


# ============================================================ converter
class TestConverter(Base):
    def test_headings(self):
        self.assertEqual(render("# H1 *i*"), "<b><u>H1 <i>i</i></u></b>")
        self.assertEqual(render("## H2"), "<b>H2</b>")
        self.assertEqual(render("### H3"), "<b><i>H3</i></b>")
        self.assertEqual(render("#### H4"), "<i><u>H4</u></i>")
        self.assertEqual(render("###### H6"), "<i><u>H6</u></i>")
        self.assertEqual(render("## Head ##"), "<b>Head</b>")
        self.assertValidRender("# H1 **b** `c` и текст")

    def test_setext(self):
        self.assertEqual(render("Title\n==="), "<b><u>Title</u></b>")
        self.assertEqual(render("Title\n---"), "<b>Title</b>")
        # |-line + --- is NOT setext (dashes become hr)
        html = render("a | b\n---")
        self.assertIn(tm.HR_LINE, html)
        self.assertNotIn("<b>", html)

    def test_emphasis(self):
        self.assertEqual(render("***x***"), "<b><i>x</i></b>")
        self.assertEqual(render("**a *b* c**"), "<b>a <i>b</i> c</b>")
        self.assertEqual(render("~~del~~"), "<s>del</s>")
        self.assertEqual(render("||спойлер||"),
                         '<span class="tg-spoiler">спойлер</span>')
        self.assertEqual(render("**x"), "**x")          # unbalanced literal
        self.assertEqual(render("snake_case_word"), "snake_case_word")
        self.assertEqual(render("__b__"), "<b>b</b>")
        self.assertEqual(render("_i_"), "<i>i</i>")

    def test_inline_code(self):
        self.assertEqual(render("`a<b&c>`"), "<code>a&lt;b&amp;c&gt;</code>")
        self.assertEqual(render("``a`b``"), "<code>a`b</code>")
        # code demoted to plain inside heading and inside bold
        self.assertEqual(render("# Head `c`"), "<b><u>Head c</u></b>")
        self.assertEqual(render("**b `c`**"), "<b>b c</b>")

    def test_fences(self):
        html = render("```python\nx = 1 # <a> & b\n```")
        self.assertEqual(html, '<pre><code class="language-python">'
                               'x = 1 # &lt;a&gt; &amp; b</code></pre>')
        self.assertEqual(render("```\nplain\n```"), "<pre>plain</pre>")
        # nested fences survive inside a longer outer fence
        html = render("````\n```\ninner\n```\n````")
        self.assertIn("```\ninner\n```", html)
        self.assertValid(html)
        # unclosed at EOF auto-closes
        self.assertIn("x=1", render("```py\nx=1"))
        self.assertIn("language-python", render("```py\nx=1\n```"))
        self.assertIn("language-powershell", render("```ps1\n$x\n```"))
        self.assertIn("<pre>tilde</pre>", render("~~~\ntilde\n~~~"))
        # bogus language -> bare pre
        html = render("```we!rd\nbody\n```")
        self.assertTrue(html.startswith("<pre>") and "language-" not in html)

    def test_lists(self):
        html = render("- a\n  - b\n    - c")
        self.assertEqual(html, "• a\n   ◦ b\n      ▪ c")
        html = render("1. a\n1. b\n1. c")
        self.assertEqual(html, "1. a\n2. b\n3. c")
        html = render("- [x] сделано\n- [ ] не сделано")
        self.assertEqual(html, "☑ сделано\n☐ не сделано")
        # fence inside a list item emits a sibling pre
        blocks = tm.md_to_blocks("- item\n  ```\n  code\n  ```\n- next")
        kinds = [b.kind for b in blocks]
        self.assertIn("pre", kinds)
        self.assertIn("list", kinds)
        joined = "\n\n".join(b.html for b in blocks)
        self.assertIn("code", joined)
        self.assertValid(joined)

    def test_tables_narrow(self):
        md = ("| Модель | AUC | n |\n|---|---:|---:|\n"
              "| judge | 0.83 | 787 |\n| entropy | 0.60 | 442 |")
        blocks = tm.md_to_blocks(md)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].kind, "table_pre")
        body = tm.html_unescape_min(tm.strip_tags(blocks[0].html))
        lines = body.split("\n")
        self.assertEqual(len(lines), 4)
        self.assertTrue(set(lines[1]) == {"─"})
        # numeric column right-aligned: 0.83 and 0.60 end at same column
        self.assertEqual(lines[2].find("0.83") + 4,
                         lines[3].find("0.60") + 4)
        self.assertValid(blocks[0].html)

    def test_tables_wide_cards(self):
        md = ("| A | B | C | D | E |\n|---|---|---|---|---|\n"
              "| Имя один | b1 | c1 | d1 | e1 |")
        html = render(md)
        self.assertIn("<b>Имя один</b>", html)
        self.assertIn("B: b1", html)
        self.assertNotIn("blockquote", html)
        self.assertValid(html)
        # >4 rows -> expandable blockquote wrap
        rows = "\n".join("| r%d | b | c | d | e |" % k for k in range(6))
        html = render("| A | B | C | D | E |\n|---|---|---|---|---|\n" + rows)
        self.assertTrue(html.startswith("<blockquote expandable>"))
        self.assertValid(html)

    def test_table_single_dash_delimiter(self):
        # GFM accepts |-|-| (single dash per cell)
        blocks = tm.md_to_blocks("| a | b |\n|-|-|\n| 1 | 2 |")
        self.assertEqual(blocks[0].kind, "table_pre")
        body = tm.html_unescape_min(tm.strip_tags(blocks[0].html))
        self.assertIn("1", body)
        self.assertIn("2", body)
        # cell-count guard still rejects false positives
        html = render("a | b\n-")
        self.assertNotIn("<pre>", html)

    def test_table_escaped_pipe_and_inline(self):
        md = "| a\\|b | **c** |\n|---|---|\n| x | *y* |"
        html = render(md)
        self.assertIn("a|b", tm.html_unescape_min(tm.strip_tags(html)))
        self.assertValid(html)

    def test_blockquotes(self):
        self.assertEqual(render("> Короткая цитата."),
                         "<blockquote>Короткая цитата.</blockquote>")
        long_q = "\n".join("> строка %d" % k for k in range(7))
        html = render(long_q)
        self.assertTrue(html.startswith("<blockquote expandable>"))
        self.assertValid(html)
        html = render("> a\n>> b")
        self.assertEqual(html.count("<blockquote"), 1)
        self.assertIn("» b", html)
        self.assertValid(html)
        # fence inside quote -> sibling pre, no pre inside blockquote
        blocks = tm.md_to_blocks("> текст\n> ```\n> code\n> ```\n> хвост")
        kinds = [b.kind for b in blocks]
        self.assertEqual(kinds, ["quote", "pre", "quote"])
        joined = "\n\n".join(b.html for b in blocks)
        self.assertValid(joined)

    def test_links(self):
        html = render("[wiki](https://en.wikipedia.org/wiki/"
                      "Bot_(disambiguation))")
        self.assertEqual(html, '<a href="https://en.wikipedia.org/wiki/'
                               'Bot_(disambiguation)">wiki</a>')
        self.assertEqual(render('[t](http://x "Заголовок")'),
                         '<a href="http://x">t</a>')
        self.assertEqual(render("[](http://x)"),
                         '<a href="http://x">http://x</a>')
        self.assertEqual(render("[t]()"), "t")
        html = render("![схема](http://x/i.png)")
        self.assertEqual(html, '<a href="http://x/i.png">🖼 схема</a>')
        html = render("![](http://x/i.png)")
        self.assertIn("изображение", html)
        # bare URL stays escaped plain text
        html = render("см. https://example.com сейчас")
        self.assertNotIn("<a", html)
        self.assertIn("https://example.com", html)
        # autolink unwrapped to bare text
        html = render("до <https://example.com> после")
        self.assertNotIn("&lt;https", html)
        self.assertIn("https://example.com", html)
        # bold inside label; code inside label demoted
        self.assertEqual(render("[**b**](http://x)"),
                         '<a href="http://x"><b>b</b></a>')
        self.assertEqual(render("[см `f()`](http://x)"),
                         '<a href="http://x">см f()</a>')

    def test_escaping(self):
        self.assertEqual(render("a<b && c>d"), "a&lt;b &amp;&amp; c&gt;d")
        self.assertEqual(render("x &nbsp; y"), "x &amp;nbsp; y")
        self.assertEqual(render("<div>лит</div>"),
                         "&lt;div&gt;лит&lt;/div&gt;")
        self.assertEqual(render("уже &amp; тут"), "уже &amp;amp; тут")

    def test_file_refs(self):
        html = render(r"смотри C:\Users\user\x.py:42 дальше")
        self.assertIn(r"<code>C:\Users\user\x.py:42</code>", html)
        html = render("файл src/a/b.ts:17:3 дальше")
        self.assertIn("<code>src/a/b.ts:17:3</code>", html)
        html = render("просто setup.py упомянут")
        self.assertNotIn("<code>", html)
        html = render("[x](https://e.com/a/b.py) линк")
        self.assertEqual(html.count("<code>"), 0)

    def test_hr_blanks_emoji(self):
        self.assertEqual(render("---"), tm.HR_LINE)
        self.assertEqual(render("***"), tm.HR_LINE)
        self.assertEqual(render("___"), tm.HR_LINE)
        blocks = tm.md_to_blocks("a\n\n\n\n\nb")
        self.assertEqual(len(blocks), 2)
        self.assertEqual(render("эмодзи 📋✅🚀 и текст"),
                         "эмодзи 📋✅🚀 и текст")
        self.assertEqual(tm.u16len("😀"), 2)
        self.assertEqual(tm.u16len("привет"), 6)

    def test_paragraph_linebreaks_preserved(self):
        html = render("строка один\nстрока два")
        self.assertEqual(html, "строка один\nстрока два")

    def test_prefix_and_suffix(self):
        blocks = [tm.Block("x" * 3800, "para"), tm.Block("y" * 3800, "para")]
        chunks = tm.chunk(blocks, prefix="СЕССИЯ demo")
        self.assertEqual(len(chunks), 2)
        self.assertTrue(chunks[0].startswith("СЕССИЯ demo\n"))
        self.assertIn("<i>(1/2)</i>", chunks[0])
        self.assertIn("<i>(2/2)</i>", chunks[1])

    def test_empty_and_whitespace(self):
        self.assertEqual(tm.md_to_blocks(""), [])
        self.assertEqual(tm.md_to_blocks("   \n  \n"), [])
        self.assertEqual(tm.chunk([]), [])

    def test_demo_md_renders_valid(self):
        blocks = tm.md_to_blocks(tm.DEMO_MD)
        chunks = tm.chunk(blocks)
        self.assertTrue(chunks)
        for c in chunks:
            self.assertValid(SUFFIX_RE.sub("", c))
            self.assertLessEqual(tm.u16len(c), 4000)
        joined = "\n\n".join(chunks)
        for needle in ('<span class="tg-spoiler">', "language-python",
                       "☑", "☐", tm.HR_LINE, "Bot_(disambiguation)",
                       # demo MUST exercise BOTH quote renderings: the long
                       # quote (>5 lines) collapses, the short one stays plain
                       "<blockquote expandable>", "<blockquote>"):
            self.assertIn(needle, joined)
        self.assertIn("telegram_mirror.py:42</code>", joined)

    def test_validator_corpus_sweep(self):
        corpus = [
            "# H `c` **b**", "текст с `code` и **b *i* u**",
            "```js\nlet a = b < c && d > e;\n```",
            "- a\n- b\n  - c `x`\n1. q\n2. w",
            "> цитата `code`\n> **жирно**",
            "| a | b |\n|---|---|\n| 1 | 2 |",
            "[l](http://x/(y)) и ![i](http://z)",
            "a<b>c & d || spoiler || нет",
            "**b `demoted` b** и `norm`",
            "```\nunclosed", "|||", "***", "_", "__",
        ]
        for md in corpus:
            html = render(md)
            self.assertEqual(validate_html(html), [],
                             "corpus failed: %r -> %r" % (md, html[:200]))


# ============================================================ chunker
class TestChunker(Base):
    def _check_invariants(self, blocks, chunks):
        self.assertTrue(chunks)
        for c in chunks:
            self.assertGreaterEqual(tm.u16len(c), 1)
            self.assertLessEqual(tm.u16len(c), 4000)
            self.assertLessEqual(tm._entities(SUFFIX_RE.sub("", c)), 92)
            self.assertEqual(validate_html(SUFFIX_RE.sub("", c)), [],
                             "chunk invalid: %r" % c[:200])
            self.assertTrue(tm.strip_tags(c).strip())
            c.encode("utf-8")  # no lone surrogates
        # visible-text reassembly (modulo reopen tags / suffixes / whitespace)
        vis_chunks = norm_ws(tm.strip_tags(
            "".join(SUFFIX_RE.sub("", c) for c in chunks)))
        vis_orig = norm_ws(tm.strip_tags(
            "\n\n".join(b.html for b in blocks)))
        self.assertEqual(vis_chunks, vis_orig)

    def test_random_docs(self):
        pool_md = [
            "# Заголовок %d", "обычный **текст** номер %d с `код%d`",
            "- пункт %d\n- ещё %d\n  - вложенный %d",
            "> цитата %d\n> строка",
            "```python\nfor i in range(%d):\n    print(i)\n```",
            "| a | b |\n|---|---|\n| %d | x |",
            "[линк%d](http://example.com/p%d) и текст",
            "текст с эмодзи 🚀😀 %d и юникодом ёж",
        ]
        rng = random.Random(42)
        for it in range(300):
            n_parts = rng.randint(1, 14)
            md = "\n\n".join(
                rng.choice(pool_md).replace("%d", str(rng.randint(0, 999)))
                for _ in range(n_parts))
            blocks = tm.md_to_blocks(md)
            if not blocks:
                continue
            chunks = tm.chunk(blocks)
            self._check_invariants(blocks, chunks)

    def test_giant_code_block(self):
        body = "\n".join("x%04d = compute(%d)  # комментарий & <тег>" % (k, k)
                         for k in range(1400))          # ~60k chars
        blocks = tm.md_to_blocks("```python\n%s\n```" % body)
        chunks = tm.chunk(blocks, max_chunks=30)   # avoid truncation here
        self.assertGreater(len(chunks), 2)
        for c in chunks:
            bare = SUFFIX_RE.sub("", c)
            self.assertTrue(bare.startswith(
                '<pre><code class="language-python">'), bare[:60])
            self.assertTrue(bare.endswith("</code></pre>"), bare[-40:])
            self.assertLessEqual(tm.u16len(c), 4000)
        self._check_invariants(blocks, chunks)

    def test_giant_paragraph(self):
        words = " ".join("слово%d" % k for k in range(1200))   # ~10k chars
        blocks = tm.md_to_blocks(words)
        chunks = tm.chunk(blocks)
        self.assertGreater(len(chunks), 1)
        self._check_invariants(blocks, chunks)

    def test_monster_single_line_pre(self):
        blocks = tm.md_to_blocks("```\n%s\n```" % ("A" * 9000))
        chunks = tm.chunk(blocks)
        for c in chunks:
            self.assertLessEqual(tm.u16len(c), 4000)
            self.assertEqual(validate_html(SUFFIX_RE.sub("", c)), [])

    def test_many_links_entity_budget(self):
        md = " и ".join("[линк%d](http://e.com/%d)" % (k, k)
                        for k in range(200))
        blocks = tm.md_to_blocks(md)
        chunks = tm.chunk(blocks)
        self.assertGreater(len(chunks), 1)
        for c in chunks:
            bare = SUFFIX_RE.sub("", c)
            self.assertLessEqual(tm._entities(bare), 92)
            self.assertEqual(validate_html(bare), [],
                             "unbalanced <a> split: %r" % bare[-200:])

    def test_emoji_dense_split(self):
        md = "старт " + "😀🚀 текст " * 900
        blocks = tm.md_to_blocks(md)
        chunks = tm.chunk(blocks)
        for c in chunks:
            self.assertLessEqual(tm.u16len(c), 4000)
            c.encode("utf-8")

    def test_entity_cap_under_u16_limit_links(self):
        # 150 tiny links: ~2k u16 units (far below limit) but 150 entities —
        # regression: was emitted as ONE >90-entity chunk (Telegram silently
        # drops formatting past ~100 entities)
        md = " ".join("[a](u%d)" % k for k in range(150))
        blocks = tm.md_to_blocks(md)
        self.assertGreater(tm._entities(blocks[0].html), tm.MAX_ENTITIES)
        self.assertLessEqual(tm.u16len(blocks[0].html),
                             tm.LIMIT_RAW - tm.SUFFIX_RESERVE)
        chunks = tm.chunk(blocks)
        self.assertGreater(len(chunks), 1)
        for c in chunks:
            bare = SUFFIX_RE.sub("", c)
            self.assertLessEqual(tm._entities(bare), tm.MAX_ENTITIES,
                                 "entity budget violated: %r" % bare[:200])
        self._check_invariants(blocks, chunks)

    def test_entity_cap_under_u16_limit_bold(self):
        # 200 short bold fragments, single paragraph under the u16 limit
        md = " ".join("**b%d**" % k for k in range(200))
        blocks = tm.md_to_blocks(md)
        chunks = tm.chunk(blocks)
        self.assertGreater(len(chunks), 1)
        for c in chunks:
            bare = SUFFIX_RE.sub("", c)
            self.assertLessEqual(tm._entities(bare), tm.MAX_ENTITIES)
        self._check_invariants(blocks, chunks)

    def test_prefix_overflow_capped(self):
        # regression: a 300-char MIRROR_PREFIX pushed chunk 1 to 4185 u16
        # units -> live 400 "message is too long"; now capped at 64 units
        orig_log = tm.LOG_PATH
        tm.LOG_PATH = os.path.join(tempfile.gettempdir(),
                                   "tm_prefix_test.log")
        try:
            blocks = [tm.Block("x" * 3800, "para"),
                      tm.Block("y" * 3800, "para")]
            chunks = tm.chunk(blocks, prefix="П" * 300)
            self.assertTrue(chunks[0].startswith("П" * 64 + "\nx"))
            for c in chunks:
                self.assertLess(tm.u16len(c), 4096)
            # escape expansion counted too: & -> &amp; (5 units each)
            chunks = tm.chunk(blocks, prefix="&" * 300)
            self.assertTrue(chunks[0].startswith("&amp;" * 12 + "\nx"))
            self.assertLess(tm.u16len(chunks[0]), 4096)
        finally:
            try:
                os.remove(tm.LOG_PATH)
            except OSError:
                pass
            tm.LOG_PATH = orig_log

    def test_truncation_notice(self):
        blocks = [tm.Block("пар%d " % k + "x" * 3600, "para")
                  for k in range(20)]
        chunks = tm.chunk(blocks)
        self.assertEqual(len(chunks), tm.MAX_CHUNKS)
        self.assertIn("Ответ обрезан", chunks[-1])

    def test_expandable_attr_preserved_on_split(self):
        long_cards = "\n\n".join(
            "<b>row%d</b>\nkey: значение %d" % (k, k) for k in range(400))
        b = tm.Block("<blockquote expandable>%s</blockquote>" % long_cards,
                     "table_cards")
        chunks = tm.chunk([b])
        self.assertGreater(len(chunks), 1)
        for c in chunks:
            bare = SUFFIX_RE.sub("", c)
            self.assertEqual(validate_html(bare), [], bare[:200])
            self.assertIn("<blockquote expandable>", bare)


# ============================================================ extraction
def T(text):
    return {"type": "text", "text": text}


def TH(text="думаю"):
    return {"type": "thinking", "thinking": text}


def TU(name, **input_):
    return {"type": "tool_use", "name": name, "input": input_, "id": "tu1"}


def A(*blocks, **kw):
    o = {"type": "assistant", "uuid": kw.pop("uuid", "a1"),
         "message": {"role": "assistant", "content": list(blocks)}}
    o.update(kw)
    return o


def U(content, **kw):
    o = {"type": "user", "uuid": kw.pop("uuid", "u1"),
         "message": {"role": "user", "content": content}}
    o.update(kw)
    return o


def CH(text="привет", chat_id="111111111", thread_id=None, **kw):
    tid = ('message_thread_id="%s" ' % thread_id) if thread_id is not None \
        else ""
    content = ('<channel source="plugin:ozon-bridge:ozon-bridge" '
               'chat_id="%s" message_id="5" %suser="the owner" ts="1">'
               '%s</channel>' % (chat_id, tid, text))
    return U(content, isMeta=True, origin={"kind": "channel"}, **kw)


def jsonl(*objs):
    return ("\n".join(json.dumps(o, ensure_ascii=False)
                      for o in objs) + "\n").encode("utf-8")


REPLY = "mcp__plugin_ozon-bridge_ozon-bridge__reply"


class TestExtraction(Base):
    def test_is_real_user_predicate(self):
        self.assertTrue(tm.is_real_user(CH()))                # channel+isMeta
        self.assertTrue(tm.is_real_user(U("обычный ввод")))
        self.assertTrue(tm.is_real_user(
            U("[Request interrupted by user]")))
        self.assertFalse(tm.is_real_user(
            {"type": "user", "toolUseResult": {}, "uuid": "x",
             "message": {"content": [
                 {"type": "tool_result", "content": "ok"}]}}))
        self.assertFalse(tm.is_real_user(U("meta", isMeta=True)))
        self.assertFalse(tm.is_real_user(
            U("<task-notification>done</task-notification>")))
        self.assertFalse(tm.is_real_user(
            U("<command-name>/foo</command-name>")))
        self.assertFalse(tm.is_real_user(
            U("<local-command-stdout>x</local-command-stdout>")))
        self.assertFalse(tm.is_real_user(
            U("<system-reminder>только это</system-reminder>")))
        self.assertTrue(tm.is_real_user(
            U("вопрос <system-reminder>x</system-reminder>")))
        self.assertFalse(tm.is_real_user(U("s", isSidechain=True)))
        self.assertFalse(tm.is_real_user({"type": "file-history-snapshot"}))
        self.assertFalse(tm.is_real_user({"type": "assistant"}))

    def test_simple_turn(self):
        res = tm.extract_turn(jsonl(CH(), A(TH(), T("Ответ **жирный**"))))
        self.assertEqual(res, [("a1#1", "Ответ **жирный**")])

    def test_gate_substring_matches_fixture(self):
        raw = jsonl(CH())
        self.assertIn(tm.GATE_SUBSTR, raw)

    def test_turn_ends_with_manual_reply(self):
        res = tm.extract_turn(jsonl(
            CH(), A(T("готовлю ответ"),
                    TU(REPLY, chat_id=111111111, text="готовлю ответ"))))
        self.assertIsInstance(res, tm.Skip)
        self.assertEqual(res.reason, "no-trailing-text")

    def test_text_after_manual_reply_mirrors_delta(self):
        res = tm.extract_turn(jsonl(
            CH(), A(TU(REPLY, chat_id=1, text="первая часть"),
                    T("вторая часть"))))
        self.assertEqual([t for _, t in res], ["вторая часть"])

    def test_manual_duplicate_exact_and_substring(self):
        res = tm.extract_turn(jsonl(
            CH(), A(TU(REPLY, chat_id=1, text="Готово: всё ок")),
            A(T("Готово: всё ок"), uuid="a2")))
        self.assertIsInstance(res, tm.Skip)
        self.assertEqual(res.reason, "manual-duplicate")
        res = tm.extract_turn(jsonl(
            CH(), A(TU(REPLY, chat_id=1, text="Готово: всё ок, детали в чате")),
            A(T("всё ок"), uuid="a2")))
        self.assertIsInstance(res, tm.Skip)
        self.assertEqual(res.reason, "manual-duplicate")

    def test_react_and_download_do_not_count(self):
        res = tm.extract_turn(jsonl(
            CH(), A(TU("mcp__plugin_ozon-bridge_ozon-bridge__react",
                       emoji="👍")),
            A(T("текст ответа"), uuid="a2")))
        self.assertEqual([t for _, t in res], ["текст ответа"])

    def test_edit_message_counts_as_manual(self):
        res = tm.extract_turn(jsonl(
            CH(), A(TU("mcp__plugin_ozon-bridge_ozon-bridge__edit_message",
                       message_id=5, text="статус: готово")),
            A(T("статус: готово"), uuid="a2")))
        self.assertIsInstance(res, tm.Skip)
        self.assertEqual(res.reason, "manual-duplicate")

    def test_compact_summary_skips(self):
        res = tm.extract_turn(jsonl(
            U("продолжай", isCompactSummary=True), A(T("что-то"))))
        self.assertIsInstance(res, tm.Skip)
        self.assertEqual(res.reason, "compact-summary")
        res = tm.extract_turn(jsonl(CH(), A(T("No response requested."))))
        self.assertIsInstance(res, tm.Skip)
        self.assertEqual(res.reason, "compact-summary")

    def test_api_error_line_excluded(self):
        res = tm.extract_turn(jsonl(
            CH(), A(T("ошибка"), isApiErrorMessage=True)))
        self.assertIsInstance(res, tm.Skip)
        self.assertEqual(res.reason, "no-trailing-text")

    def test_fallback_block_ends_walk(self):
        res = tm.extract_turn(jsonl(
            CH(), A(T("до"), {"type": "fallback"}, T("после"))))
        self.assertEqual([t for _, t in res], ["после"])

    def test_multiline_join(self):
        res = tm.extract_turn(jsonl(
            CH(), A(T("один"), uuid="a1"), A(T("два"), uuid="a2")))
        self.assertEqual("\n\n".join(t for _, t in res), "один\n\nдва")
        self.assertEqual([k for k, _ in res], ["a1#0", "a2#0"])

    def test_rapid_fire_empty(self):
        res = tm.extract_turn(jsonl(CH(uuid="u1"), CH(uuid="u2")))
        self.assertIsInstance(res, tm.Skip)
        self.assertEqual(res.reason, "no-trailing-text")

    def test_malformed_lines_tolerated(self):
        raw = jsonl(CH()) + b"{broken json\n" + jsonl(A(T("ok")))
        res = tm.extract_turn(raw)
        self.assertEqual([t for _, t in res], ["ok"])

    def test_no_user_line(self):
        res = tm.extract_turn(jsonl(A(T("одинокий ассистент"))))
        self.assertIsInstance(res, tm.Skip)
        self.assertEqual(res.reason, "no-user-line-in-tail")

    def test_thinking_skipped(self):
        res = tm.extract_turn(jsonl(CH(), A(T("текст"), TH("мысли"))))
        self.assertEqual([t for _, t in res], ["текст"])

    def test_uuidless_lines_get_content_hash_keys(self):
        # uuid-less assistant lines must NOT share a '?#idx' key across
        # turns (cross-turn ledger collision would skip the later turn)
        def a_nouuid(text):
            return {"type": "assistant", "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": text}]}}

        r1 = tm.extract_turn(jsonl(CH(), a_nouuid("первый ответ")))
        r2 = tm.extract_turn(jsonl(CH(uuid="u2"), a_nouuid("второй ответ")))
        k1 = [k for k, _ in r1]
        k2 = [k for k, _ in r2]
        self.assertNotEqual(k1, k2)
        for k in k1 + k2:
            self.assertNotIn("?", k)
        # same text -> same key (idempotency across Stop re-fires preserved)
        r3 = tm.extract_turn(jsonl(CH(), a_nouuid("первый ответ")))
        self.assertEqual(k1, [k for k, _ in r3])

    def test_replay_counts(self):
        """Whole-file replay: totals and reasons of a small transcript."""
        path = os.path.join(tempfile.mkdtemp(prefix="tm_test_"), "t.jsonl")
        with open(path, "wb") as f:
            f.write(jsonl(CH(), A(T("ответ")),
                          CH(uuid="u2"), A(TU(REPLY, chat_id="1", text="x")),
                          U("вопрос", uuid="u3"), A(T("раз"), T("два")))
                    + b"not json\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            got = tm.replay_all(path, verbose=False)
        self.assertEqual(got, (3, 2, 1, len("раз\n\nдва")), buf.getvalue())
        self.assertIn("bad_lines=1", buf.getvalue())
        self.assertIn("skip:no-trailing-text: 1", buf.getvalue())


# ============================================================ run()/delivery
class RunBase(unittest.TestCase):
    PATCH = ("HOOKS_DIR", "LOG_PATH", "STATE_PATH", "LOCK_PATH", "SPOOL_PATH",
             "ENV_PATH", "ACCESS_PATH", "KILL_SWITCH", "PACING_S",
             "LOCK_WAIT_S", "DEADLINE_S")

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="tm_test_")
        self.orig = {k: getattr(tm, k) for k in self.PATCH}
        tm.HOOKS_DIR = self.dir
        tm.LOG_PATH = os.path.join(self.dir, "log.txt")
        tm.STATE_PATH = os.path.join(self.dir, "state.json")
        tm.LOCK_PATH = os.path.join(self.dir, "lock")
        tm.SPOOL_PATH = os.path.join(self.dir, "spool.jsonl")
        tm.ENV_PATH = os.path.join(self.dir, ".env")
        tm.ACCESS_PATH = os.path.join(self.dir, "access.json")
        tm.KILL_SWITCH = os.path.join(self.dir, "mirror.off")
        tm.PACING_S = 0
        tm.LOCK_WAIT_S = 1
        self.write_env()
        self.transcript = os.path.join(self.dir, "t.jsonl")

    def tearDown(self):
        for k, v in self.orig.items():
            setattr(tm, k, v)
        tm._TOKEN = None
        shutil.rmtree(self.dir, ignore_errors=True)

    # Base env pins the LEGACY (whole-message HTML) path so the pre-hybrid
    # suite keeps asserting HTML-sender behavior unchanged. Hybrid tests use
    # RichBase (MIRROR_RICH=1). `extra` is appended last, so a test can flip
    # the flag (later key wins in load_env).
    def write_env(self, extra=""):
        with open(tm.ENV_PATH, "w", encoding="utf-8") as f:
            f.write("TELEGRAM_BOT_TOKEN=%s\n"
                    "TELEGRAM_PROXY=http://127.0.0.1:10809\n"
                    "MIRROR_CHAT_ID=111111111\nMIRROR_RICH=0\n%s"
                    % (FAKE_TOKEN, extra))

    def write_transcript(self, *objs):
        with open(self.transcript, "wb") as f:
            f.write(jsonl(*objs))

    def payload(self, **kw):
        p = {"session_id": "sess-1", "transcript_path": self.transcript,
             "hook_event_name": "Stop"}
        p.update(kw)
        return p

    def ok_sender(self):
        calls = []

        def send(html, cfg, plain=False):
            calls.append((html, plain))
            return tm.SendResult(True, 200, "", message_id=len(calls))

        return calls, send

    def read(self, path):
        if not os.path.exists(path):
            return ""
        with open(path, encoding="utf-8") as f:
            return f.read()


class TestRunPipeline(RunBase):
    def test_mirror_and_idempotent_and_append(self):
        self.write_transcript(CH(), A(T("Ответ **раз**")))
        calls, send = self.ok_sender()
        self.assertEqual(tm.run(self.payload(), send_func=send), "mirror")
        self.assertEqual(len(calls), 1)
        self.assertIn("<b>раз</b>", calls[0][0])
        # re-fired Stop -> 0 sends
        self.assertEqual(tm.run(self.payload(), send_func=send), "idempotent")
        self.assertEqual(len(calls), 1)
        # appended text -> only NEW blocks delivered
        with open(self.transcript, "ab") as f:
            f.write(jsonl(A(T("добавка **два**"), uuid="a2")))
        self.assertEqual(tm.run(self.payload(), send_func=send), "mirror")
        self.assertEqual(len(calls), 2)
        self.assertIn("два", calls[1][0])
        self.assertNotIn("раз", calls[1][0])
        # state survives restart (reload from disk)
        st = json.loads(self.read(tm.STATE_PATH))
        self.assertIn("a1#0", st["sessions"]["sess-1"]["keys"])
        self.assertIn("a2#0", st["sessions"]["sess-1"]["keys"])

    def test_guards(self):
        self.write_transcript(CH(), A(T("x")))
        calls, send = self.ok_sender()
        self.assertEqual(tm.run({"hook_event_name": "SubagentStop"},
                                send_func=send), "not-stop")
        self.assertEqual(tm.run(self.payload(agent_id="ag1"),
                                send_func=send), "subagent")
        open(tm.KILL_SWITCH, "w").close()
        self.assertEqual(tm.run(self.payload(), send_func=send),
                         "kill-switch")
        os.remove(tm.KILL_SWITCH)
        self.write_env("MIRROR_ENABLED=0\n")
        self.assertEqual(tm.run(self.payload(), send_func=send), "disabled")
        self.write_env()
        with open(tm.ENV_PATH, "w", encoding="utf-8") as f:
            f.write("TELEGRAM_PROXY=http://127.0.0.1:10809\n")
        self.assertEqual(tm.run(self.payload(), send_func=send), "no-token")
        self.assertEqual(len(calls), 0)

    def test_gate_blocks_console_session(self):
        self.write_transcript(U("консольный ввод"), A(T("ответ")))
        calls, send = self.ok_sender()
        self.assertEqual(tm.run(self.payload(), send_func=send),
                         "gate-no-channel")
        self.assertEqual(len(calls), 0)

    def test_chat_id_from_access_json(self):
        with open(tm.ENV_PATH, "w", encoding="utf-8") as f:
            f.write("TELEGRAM_BOT_TOKEN=%s\n" % FAKE_TOKEN)
        with open(tm.ACCESS_PATH, "w", encoding="utf-8") as f:
            json.dump({"allowFrom": [111111111],
                       "pending": [2222222222]}, f)
        self.write_transcript(CH(), A(T("x")))
        seen = {}

        def send(html, cfg, plain=False):
            seen["chat_id"] = cfg.chat_id
            return tm.SendResult(True, 200, "", 1)

        self.assertEqual(tm.run(self.payload(), send_func=send), "mirror")
        self.assertEqual(seen["chat_id"], "111111111")

    def test_fallback_gated_and_forced(self):
        p = self.payload(transcript_path=os.path.join(self.dir, "nope.jsonl"),
                         last_assistant_message="привет из fallback")
        calls, send = self.ok_sender()
        self.assertEqual(tm.run(p, send_func=send), "skip:fallback-no-gate")
        self.assertEqual(len(calls), 0)
        self.write_env("MIRROR_FORCE=1\n")
        self.assertEqual(tm.run(p, send_func=send), "mirror-fallback")
        self.assertEqual(len(calls), 1)
        self.assertEqual(tm.run(p, send_func=send), "idempotent")
        self.assertEqual(len(calls), 1)

    def test_no_user_line_in_tail_engages_fallback(self):
        # §11: tail cap exceeded but the channel gate PASSED on the
        # transcript -> fallback runs WITHOUT the MIRROR_FORCE gate
        self.write_transcript(CH(), A(T("хвост один")),
                              A(T("хвост два"), uuid="a2"))
        p = self.payload(last_assistant_message="текст из fallback")
        calls, send = self.ok_sender()
        orig_cap = tm.TAIL_PARSE_CAP
        tm.TAIL_PARSE_CAP = 1
        try:
            self.assertEqual(tm.run(p, send_func=send), "mirror-fallback")
            self.assertEqual(len(calls), 1)
            self.assertIn("из fallback", calls[0][0])
            # idempotent on re-fire
            self.assertEqual(tm.run(p, send_func=send), "idempotent")
            self.assertEqual(len(calls), 1)
        finally:
            tm.TAIL_PARSE_CAP = orig_cap
        # missing transcript (gate could NOT run) stays force-gated
        p2 = self.payload(
            transcript_path=os.path.join(self.dir, "nope.jsonl"),
            last_assistant_message="без гейта")
        self.assertEqual(tm.run(p2, send_func=send), "skip:fallback-no-gate")
        self.assertEqual(len(calls), 1)

    def test_corrupt_state_resets(self):
        with open(tm.STATE_PATH, "w", encoding="utf-8") as f:
            f.write("{broken")
        self.write_transcript(CH(), A(T("x")))
        calls, send = self.ok_sender()
        self.assertEqual(tm.run(self.payload(), send_func=send), "mirror")

    def test_lock_stale_broken_and_held(self):
        self.write_transcript(CH(), A(T("x")))
        calls, send = self.ok_sender()
        open(tm.LOCK_PATH, "w").close()
        old = time.time() - 500
        os.utime(tm.LOCK_PATH, (old, old))
        t0 = time.monotonic()
        self.assertEqual(tm.run(self.payload(), send_func=send), "mirror")
        self.assertLess(time.monotonic() - t0, 2)      # stale broken fast
        self.assertFalse(os.path.exists(tm.LOCK_PATH))  # released
        # fresh lock held -> waits LOCK_WAIT_S then proceeds UN-OWNED
        open(tm.LOCK_PATH, "w").close()
        self.assertEqual(tm.run(self.payload(), send_func=send),
                         "idempotent")
        # regression: run() must NOT delete a live lock it never acquired
        self.assertTrue(os.path.exists(tm.LOCK_PATH))
        os.remove(tm.LOCK_PATH)

    def test_fallback_does_not_delete_foreign_lock(self):
        self.write_env("MIRROR_FORCE=1\n")
        p = self.payload(transcript_path=os.path.join(self.dir, "nope.jsonl"),
                         last_assistant_message="fallback под чужим локом")
        calls, send = self.ok_sender()
        open(tm.LOCK_PATH, "w").close()      # fresh foreign lock
        self.assertEqual(tm.run(p, send_func=send), "mirror-fallback")
        self.assertTrue(os.path.exists(tm.LOCK_PATH))   # NOT deleted
        os.remove(tm.LOCK_PATH)

    def test_uuidless_turns_do_not_collide_in_ledger(self):
        def a_nouuid(text):
            return {"type": "assistant", "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": text}]}}

        self.write_transcript(CH(), a_nouuid("первый ответ"))
        calls, send = self.ok_sender()
        self.assertEqual(tm.run(self.payload(), send_func=send), "mirror")
        # a LATER turn with another uuid-less line must not be treated
        # as already-delivered (old '?#0' key collided across turns)
        self.write_transcript(CH(uuid="u2"), a_nouuid("второй ответ"))
        self.assertEqual(tm.run(self.payload(), send_func=send), "mirror")
        self.assertEqual(len(calls), 2)
        self.assertIn("второй", calls[1][0])

    def test_deadline_leaves_margin_for_hook_timeout(self):
        # the live registration uses hook timeout 60 s; the internal deadline
        # must leave spool+ledger headroom below it (60==60 was a kill race)
        self.assertLessEqual(self.orig["DEADLINE_S"], 45.0)

    def test_concurrent_runs_single_send(self):
        self.write_transcript(CH(), A(T("гонка")))
        sends = []
        lockstep = threading.Lock()

        def send(html, cfg, plain=False):
            with lockstep:
                sends.append(html)
            time.sleep(0.05)
            return tm.SendResult(True, 200, "", 1)

        results = []

        def worker():
            results.append(tm.run(self.payload(), send_func=send))

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        self.assertEqual(len(sends), 1, results)
        self.assertEqual(sorted(results), ["idempotent", "mirror"])

    def test_dry_run_prints_no_send(self):
        self.write_transcript(CH(), A(T("# Заголовок\n\nтекст **b**")))
        buf = io.StringIO()

        def boom(*a, **k):
            raise AssertionError("send called in dry-run")

        with contextlib.redirect_stdout(buf):
            decision = tm.run(self.payload(), send_func=boom, dry=True)
        self.assertEqual(decision, "mirror-dry")
        out = buf.getvalue()
        self.assertIn("<b><u>Заголовок</u></b>", out)


class TestInterim(RunBase):
    """v2.1: PostToolUse pass mirrors completed narration blocks."""

    def turn(self):
        return [
            CH("задача"),
            A(T("нарация-1: смотрю логи"), uuid="a1"),
            A(TU("Bash", command="ls"), uuid="a2"),
            A(T("нарация-2: чиню конфиг"), uuid="a3"),
            A(TU("Edit", file_path="x"), uuid="a4"),
            A(T("финальный ответ"), uuid="a5"),
        ]

    def test_interim_sends_completed_only(self):
        self.write_transcript(*self.turn())
        calls, send = self.ok_sender()
        dec = tm.run(self.payload(hook_event_name="PostToolUse"),
                     send_func=send)
        self.assertEqual(dec, "interim")
        joined = "".join(h for h, _ in calls)
        self.assertIn("нарация-1", joined)
        self.assertIn("нарация-2", joined)
        self.assertIn(tm.INTERIM_PREFIX, joined)
        self.assertNotIn("финальный ответ", joined)
        # two narration blocks -> two separate messages
        self.assertEqual(len(calls), 2)

    def test_interim_idempotent_then_stop_sends_final(self):
        self.write_transcript(*self.turn())
        calls, send = self.ok_sender()
        self.assertEqual(tm.run(self.payload(hook_event_name="PostToolUse"),
                                send_func=send), "interim")
        self.assertEqual(tm.run(self.payload(hook_event_name="PostToolUse"),
                                send_func=send), "interim-empty")
        n_interim = len(calls)
        self.assertEqual(tm.run(self.payload(), send_func=send), "mirror")
        final = "".join(h for h, _ in calls[n_interim:])
        self.assertIn("финальный ответ", final)
        self.assertNotIn("нарация-1", final)

    def test_interim_nothing_completed(self):
        self.write_transcript(CH(), A(T("только финал"), uuid="a1"))
        calls, send = self.ok_sender()
        self.assertEqual(tm.run(self.payload(hook_event_name="PostToolUse"),
                                send_func=send), "interim-empty")
        self.assertEqual(calls, [])

    def test_interim_skips_manual_duplicate_block(self):
        reply = "mcp__plugin_ozon-bridge_ozon-bridge__reply"
        self.write_transcript(
            CH(),
            A(T("текст который ушёл руками"), uuid="a1"),
            A(TU(reply, text="текст который ушёл руками — и больше"),
              uuid="a2"),
        )
        calls, send = self.ok_sender()
        self.assertEqual(tm.run(self.payload(hook_event_name="PostToolUse"),
                                send_func=send), "interim-empty")
        self.assertEqual(calls, [])

    def test_interim_guards(self):
        self.write_transcript(*self.turn())
        calls, send = self.ok_sender()
        self.assertEqual(tm.run(self.payload(hook_event_name="PostToolUse",
                                             agent_id="ag1"),
                                send_func=send), "subagent")
        open(tm.KILL_SWITCH, "w").close()
        try:
            self.assertEqual(
                tm.run(self.payload(hook_event_name="PostToolUse"),
                       send_func=send), "kill-switch")
        finally:
            os.remove(tm.KILL_SWITCH)
        self.assertEqual(calls, [])

    def test_interim_dry_never_writes_ledger_on_empty_render(self):
        # regression: empty-render narration wrote the real ledger before the
        # `if dry` guard, so a --dry-run could mark a block "seen" and the live
        # pass would then skip it (lost message).
        self.write_transcript(*self.turn())
        orig_chunk = tm.chunk
        tm.chunk = lambda *a, **k: []          # force empty render
        try:
            self.assertFalse(os.path.exists(tm.STATE_PATH))
            tm.run(self.payload(hook_event_name="PostToolUse"), dry=True)
            self.assertFalse(os.path.exists(tm.STATE_PATH),
                             "dry-run must not create/write the state ledger")
        finally:
            tm.chunk = orig_chunk

    def test_interim_delivery_failure_leaves_ledger_clean(self):
        self.write_transcript(*self.turn())

        def bad_send(html, cfg, plain=False):
            return tm.SendResult(False, 0, "network down")

        dec = tm.run(self.payload(hook_event_name="PostToolUse"),
                     send_func=bad_send)
        self.assertEqual(dec, "interim-failed")
        # nothing ledgered -> a later pass retries and succeeds
        calls, send = self.ok_sender()
        self.assertEqual(tm.run(self.payload(hook_event_name="PostToolUse"),
                                send_func=send), "interim")
        self.assertEqual(len(calls), 2)


class TestDeliveryLadder(RunBase):
    def _mirror_payload(self, text="Ответ **x**"):
        self.write_transcript(CH(), A(T(text)))
        return self.payload()

    def test_html_rejected_plain_fallback(self):
        p = self._mirror_payload()
        calls = []

        def send(html, cfg, plain=False):
            calls.append((html, plain))
            if not plain:
                return tm.SendResult(
                    False, 400, "Bad Request: can't parse entities: "
                    "Unsupported start tag")
            return tm.SendResult(True, 200, "", 2)

        self.assertEqual(tm.run(p, send_func=send), "mirror")
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[1][1])                   # plain resend
        self.assertNotIn("<", calls[1][0])             # no tags
        self.assertIn("x", calls[1][0])

    def test_too_long_plain_resplit(self):
        p = self._mirror_payload("слово " * 400)
        calls = []

        def send(html, cfg, plain=False):
            calls.append((html, plain))
            if not plain:
                return tm.SendResult(False, 400,
                                     "Bad Request: message is too long")
            return tm.SendResult(True, 200, "", 2)

        self.assertEqual(tm.run(p, send_func=send), "mirror")
        self.assertTrue(all(pl for _, pl in calls[1:]))
        for html, pl in calls[1:]:
            self.assertLessEqual(tm.u16len(html), 2000)

    def test_429_single_retry(self):
        p = self._mirror_payload()
        calls = []
        sleeps = []
        orig_sleep = time.sleep
        tm.time.sleep = lambda s: sleeps.append(s)
        try:
            def send(html, cfg, plain=False):
                calls.append(html)
                if len(calls) == 1:
                    return tm.SendResult(False, 429, "Too Many Requests",
                                         retry_after=2)
                return tm.SendResult(True, 200, "", 1)

            self.assertEqual(tm.run(p, send_func=send), "mirror")
            self.assertEqual(len(calls), 2)
            self.assertIn(2, sleeps)
            self.assertTrue(all(s <= 15 for s in sleeps))
        finally:
            tm.time.sleep = orig_sleep

    def test_network_down_spools_not_marked(self):
        p = self._mirror_payload()
        calls = []
        orig_sleep = time.sleep
        tm.time.sleep = lambda s: None
        try:
            def send(html, cfg, plain=False):
                calls.append(html)
                return tm.SendResult(
                    False, None,
                    "URLError(ConnectionRefusedError(10061))")

            self.assertEqual(tm.run(p, send_func=send), "mirror-failed")
        finally:
            tm.time.sleep = orig_sleep
        self.assertEqual(len(calls), 1 + tm.RETRIES)   # retries happened
        spooled = self.read(tm.SPOOL_PATH)
        self.assertIn('"reason": "network"', spooled)
        st = self.read(tm.STATE_PATH)
        self.assertNotIn("a1#0", st)                   # ledger NOT marked
        self.assertIn("ERROR", self.read(tm.LOG_PATH))

    def test_401_no_retry_spool(self):
        p = self._mirror_payload()
        calls = []

        def send(html, cfg, plain=False):
            calls.append(html)
            return tm.SendResult(False, 401, "Unauthorized")

        self.assertEqual(tm.run(p, send_func=send), "mirror-failed")
        self.assertEqual(len(calls), 1)
        self.assertIn("auth-401", self.read(tm.SPOOL_PATH))

    def test_deadline_abort_spools(self):
        p = self._mirror_payload()
        tm.DEADLINE_S = -1

        def send(html, cfg, plain=False):
            return tm.SendResult(True, 200, "", 1)

        self.assertEqual(tm.run(p, send_func=send), "mirror-failed")
        self.assertIn("deadline", self.read(tm.SPOOL_PATH))


class TestSecurity(RunBase):
    def test_token_never_leaks(self):
        p = self.payload()
        self.write_transcript(CH(), A(T("секретный тест")))

        def send(html, cfg, plain=False):
            # exception text embeds the token — the #1 leak vector
            return tm.SendResult(
                False, None,
                "URLError at https://api.telegram.org/bot%s/sendMessage"
                % FAKE_TOKEN)

        orig_sleep = time.sleep
        tm.time.sleep = lambda s: None
        try:
            tm.run(p, send_func=send)
        finally:
            tm.time.sleep = orig_sleep
        for path in (tm.LOG_PATH, tm.SPOOL_PATH, tm.STATE_PATH):
            content = self.read(path)
            self.assertNotIn(FAKE_TOKEN, content, path)
        self.assertIn("***TOKEN***", self.read(tm.LOG_PATH))

    def test_redact_masks_url_fragment(self):
        tm._TOKEN = FAKE_TOKEN
        s = tm.redact("HTTPError('https://api.telegram.org/bot%s/x')"
                      % FAKE_TOKEN)
        self.assertNotIn(FAKE_TOKEN, s)
        self.assertIn("***TOKEN***", s)

    def test_renderer_crash_plain_delivery(self):
        self.write_transcript(CH(), A(T("текст для краш-теста")))
        orig = tm.md_to_blocks
        tm.md_to_blocks = lambda *a, **k: 1 / 0
        try:
            calls, send = self.ok_sender()
            self.assertEqual(tm.run(self.payload(), send_func=send), "mirror")
            self.assertEqual(len(calls), 1)
            self.assertNotIn("<", calls[0][0])
            self.assertIn("краш-теста", calls[0][0])
        finally:
            tm.md_to_blocks = orig

    def test_unwritable_log_swallowed(self):
        tm.LOG_PATH = os.path.join(self.dir, "no_dir_here", "x", "log.txt")
        tm.HOOKS_DIR = os.path.join(self.dir, "no_dir_here", "x")
        try:
            tm.log("INFO", "должно молча провалиться или создать dir")
        except Exception as e:
            self.fail("log raised %r" % e)


class TestHookModeSubprocess(unittest.TestCase):
    """Real subprocess: silent + exit 0. Payloads chosen so the run
    returns before any network use (bad stdin / not-stop / subagent)."""
    SCRIPT = os.path.join(HOOKS, "telegram_mirror.py")

    def _run(self, stdin_bytes):
        return subprocess.run([sys.executable, self.SCRIPT],
                              input=stdin_bytes, capture_output=True,
                              timeout=90)

    def test_bad_stdin_silent_exit0(self):
        p = self._run(b"this is not json{{{")
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, b"")
        self.assertEqual(p.stderr, b"")

    def test_not_stop_event_silent_exit0(self):
        p = self._run(json.dumps(
            {"hook_event_name": "SubagentStop"}).encode())
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, b"")
        self.assertEqual(p.stderr, b"")

    def test_subagent_silent_exit0(self):
        p = self._run(json.dumps(
            {"hook_event_name": "Stop", "agent_id": "ag-1",
             "session_id": "x"}).encode())
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, b"")
        self.assertEqual(p.stderr, b"")


# ============================================================ hybrid splitter
class TestSplitter(Base):
    def test_interleaved_order(self):
        segs = tm.split_code_segments(
            "вступление **b**\n\n```python\nx = 1\n```\n\nхвост *i*")
        self.assertEqual([s[0] for s in segs], ["rich", "code", "rich"])
        self.assertEqual(segs[0][1], "вступление **b**")
        self.assertEqual(segs[1][1], "python")
        self.assertEqual(segs[1][2], "x = 1")
        self.assertEqual(segs[2][1], "хвост *i*")

    def test_tilde_fence(self):
        segs = tm.split_code_segments("до\n\n~~~js\nlet a=1;\n~~~\n\nпосле")
        self.assertEqual([s[0] for s in segs], ["rich", "code", "rich"])
        self.assertEqual(segs[1][1], "js")
        self.assertEqual(segs[1][2], "let a=1;")

    def test_nested_longer_outer_fence(self):
        # inner ``` inside a ```` block stays part of the code body
        segs = tm.split_code_segments("````\n```\ninner\n```\n````")
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0][0], "code")
        self.assertIn("```\ninner\n```", segs[0][2])

    def test_indented_fence_dedents_body(self):
        segs = tm.split_code_segments("  ```\n  code line\n  ```")
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0][0], "code")
        self.assertEqual(segs[0][2], "code line")   # opening indent stripped

    def test_no_code_single_rich(self):
        segs = tm.split_code_segments("# Заголовок\n\nтолько проза `inline`")
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0][0], "rich")
        self.assertIn("только проза", segs[0][1])

    def test_only_code_no_rich(self):
        segs = tm.split_code_segments("```bash\nls -la\n```")
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0][0], "code")
        self.assertEqual(segs[0][1], "bash")

    def test_two_adjacent_code_blocks(self):
        segs = tm.split_code_segments("```\na\n```\n\n```\nb\n```")
        self.assertEqual([s[0] for s in segs], ["code", "code"])

    def test_unclosed_fence_at_eof(self):
        segs = tm.split_code_segments("текст\n\n```py\nx = 1")
        self.assertEqual([s[0] for s in segs], ["rich", "code"])
        self.assertEqual(segs[1][1], "py")
        self.assertEqual(segs[1][2], "x = 1")

    def test_empty_and_whitespace(self):
        self.assertEqual(tm.split_code_segments(""), [])
        self.assertEqual(tm.split_code_segments("   \n\n  "), [])

    def test_split_rich_under_limit(self):
        self.assertEqual(tm.split_rich("короткий текст"), ["короткий текст"])

    def test_split_rich_over_limit_paragraphs(self):
        md = "\n\n".join("параграф %d %s" % (k, "x" * 1000)
                         for k in range(40))
        self.assertGreater(tm.u8len(md), tm.RICH_LIMIT)
        parts = tm.split_rich(md)
        self.assertGreater(len(parts), 1)
        for p in parts:
            self.assertLessEqual(tm.u8len(p), tm.RICH_LIMIT)
        # visible content preserved (order + all paragraphs)
        self.assertEqual("\n\n".join(parts), md)

    def test_split_rich_single_giant_paragraph(self):
        md = "y" * (tm.RICH_LIMIT + 5000)          # one paragraph, no \n\n
        parts = tm.split_rich(md)
        self.assertGreater(len(parts), 1)
        for p in parts:
            self.assertLessEqual(tm.u8len(p), tm.RICH_LIMIT)
        self.assertEqual("".join(parts), md)


# ============================================================ rich sender
class TestRichSender(unittest.TestCase):
    """telegram_send_rich builds a correct sendRichMessage request without
    ever opening a socket (fake opener) and never surfaces the token."""

    def test_builds_request(self):
        captured = {}

        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"ok":true,"result":{"message_id":77}}'

        class FakeOpener:
            def open(self, req, timeout=None):
                captured["url"] = req.full_url
                captured["data"] = req.data
                captured["ctype"] = req.get_header("Content-type")
                return FakeResp()

        orig = tm.urllib.request.build_opener
        tm.urllib.request.build_opener = lambda *a, **k: FakeOpener()
        try:
            cfg = tm.Cfg(token=FAKE_TOKEN, proxy="http://127.0.0.1:10809",
                         chat_id="111111111")
            r = tm.telegram_send_rich("# H\n\n**b**", cfg, thread_id=42)
        finally:
            tm.urllib.request.build_opener = orig
        self.assertTrue(r.ok)
        self.assertEqual(r.message_id, 77)
        self.assertIn("sendRichMessage", captured["url"])
        self.assertEqual(captured["ctype"], "application/json")
        body = json.loads(captured["data"].decode("utf-8"))
        self.assertEqual(body["chat_id"], "111111111")
        self.assertEqual(body["rich_message"], {"markdown": "# H\n\n**b**"})
        self.assertEqual(body["message_thread_id"], 42)

    def test_no_thread_id_omitted(self):
        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"ok":true,"result":{"message_id":1}}'

        captured = {}

        class FakeOpener:
            def open(self, req, timeout=None):
                captured["data"] = req.data
                return FakeResp()

        orig = tm.urllib.request.build_opener
        tm.urllib.request.build_opener = lambda *a, **k: FakeOpener()
        try:
            cfg = tm.Cfg(token=FAKE_TOKEN, proxy="", chat_id="1")
            tm.telegram_send_rich("plain", cfg)
        finally:
            tm.urllib.request.build_opener = orig
        body = json.loads(captured["data"].decode("utf-8"))
        self.assertNotIn("message_thread_id", body)

    def test_ok_false_parsed(self):
        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"ok":false,"description":"bad markdown"}'

        class FakeOpener:
            def open(self, req, timeout=None):
                return FakeResp()

        orig = tm.urllib.request.build_opener
        tm.urllib.request.build_opener = lambda *a, **k: FakeOpener()
        try:
            cfg = tm.Cfg(token=FAKE_TOKEN, proxy="", chat_id="1")
            r = tm.telegram_send_rich("x", cfg)
        finally:
            tm.urllib.request.build_opener = orig
        self.assertFalse(r.ok)
        self.assertIn("bad markdown", r.description)


# ============================================================ hybrid run/interim
class RichBase(RunBase):
    """MIRROR_RICH=1 harness with BOTH senders mocked (zero network)."""

    def write_env(self, extra=""):
        with open(tm.ENV_PATH, "w", encoding="utf-8") as f:
            f.write("TELEGRAM_BOT_TOKEN=%s\n"
                    "TELEGRAM_PROXY=http://127.0.0.1:10809\n"
                    "MIRROR_CHAT_ID=111111111\nMIRROR_RICH=1\n%s"
                    % (FAKE_TOKEN, extra))

    def senders(self):
        html_calls, rich_calls = [], []

        def html_send(html, cfg, plain=False):
            html_calls.append((html, plain))
            return tm.SendResult(True, 200, "", message_id=len(html_calls))

        def rich_send(md, cfg, thread_id=None):
            rich_calls.append((md, thread_id))
            return tm.SendResult(True, 200, "", message_id=len(rich_calls))

        return html_calls, rich_calls, html_send, rich_send


class TestRunHybrid(RichBase):
    def test_routing_prose_to_rich_code_to_html(self):
        md = "Вступление **жирный**\n\n```python\nx = 1\n```\n\nхвост *i*"
        self.write_transcript(CH(), A(T(md)))
        hc, rc, hs, rs = self.senders()
        self.assertEqual(
            tm.run(self.payload(), send_func=hs, rich_send_func=rs), "mirror")
        # two rich (intro, tail), one html (code)
        self.assertEqual(len(rc), 2)
        self.assertEqual(len(hc), 1)
        self.assertIn("**жирный**", rc[0][0])          # raw markdown to rich
        self.assertIn("хвост *i*", rc[1][0])
        self.assertIn('<pre><code class="language-python">', hc[0][0])
        self.assertIn("x = 1", hc[0][0])
        self.assertFalse(hc[0][1])                      # HTML, not plain

    def test_rich_failure_falls_back_to_html(self):
        self.write_transcript(CH(), A(T("только **проза** без кода")))
        hc = []

        def rich_send(md, cfg, thread_id=None):
            return tm.SendResult(False, 400, "Bad Request: rich rejected")

        def html_send(html, cfg, plain=False):
            hc.append((html, plain))
            return tm.SendResult(True, 200, "", message_id=len(hc))

        self.assertEqual(
            tm.run(self.payload(), send_func=html_send,
                   rich_send_func=rich_send), "mirror")
        self.assertGreaterEqual(len(hc), 1)
        self.assertIn("<b>проза</b>", hc[0][0])         # HTML converter used
        self.assertIn("HTML fallback", self.read(tm.LOG_PATH))   # logged

    def test_rich_failure_later_repeats_nothing(self):
        big = "\n\n".join("параграф%d %s" % (k, "x" * 1000)
                          for k in range(40))
        self.write_transcript(CH(), A(T(big)))
        hc, rc, hs, rs = self.senders()

        def fail_second(md, cfg, thread_id=None):
            if rc:
                return tm.SendResult(False, 500, "server error")
            return rs(md, cfg, thread_id)

        self.assertEqual(
            tm.run(self.payload(), send_func=hs, rich_send_func=fail_second),
            "mirror")
        got = re.findall(r"параграф\d+", rc[0][0] + "".join(h for h, _ in hc))
        self.assertEqual(got, ["параграф%d" % k for k in range(40)])

    def test_rich_429_is_waited_out(self):
        self.write_transcript(CH(), A(T("проза")))
        hc, rc, hs, rs = self.senders()
        results = [tm.SendResult(False, 429, "Too Many Requests",
                                 retry_after=0.01)]
        self.assertEqual(
            tm.run(self.payload(), send_func=hs,
                   rich_send_func=lambda *a: results.pop() if results
                   else rs(*a)), "mirror")
        self.assertEqual((len(rc), len(hc)), (1, 0))

    def test_rich_over_limit_chunks_on_paragraphs(self):
        big = "\n\n".join("параграф %d %s" % (k, "x" * 1000)
                          for k in range(40))
        self.write_transcript(CH(), A(T(big)))
        hc, rc, hs, rs = self.senders()
        self.assertEqual(
            tm.run(self.payload(), send_func=hs, rich_send_func=rs), "mirror")
        self.assertGreater(len(rc), 1)                  # split into >1 rich
        self.assertEqual(len(hc), 0)                    # no code
        for md, _ in rc:
            self.assertLessEqual(len(md.encode("utf-8")), tm.RICH_LIMIT)

    def test_default_rich_on_when_key_absent(self):
        with open(tm.ENV_PATH, "w", encoding="utf-8") as f:
            f.write("TELEGRAM_BOT_TOKEN=%s\n"
                    "TELEGRAM_PROXY=http://127.0.0.1:10809\n"
                    "MIRROR_CHAT_ID=111111111\n" % FAKE_TOKEN)
        self.write_transcript(CH(), A(T("просто проза")))
        hc, rc, hs, rs = self.senders()
        self.assertEqual(
            tm.run(self.payload(), send_func=hs, rich_send_func=rs), "mirror")
        self.assertEqual(len(rc), 1)                    # rich path by default
        self.assertEqual(len(hc), 0)

    def test_mirror_rich_off_uses_legacy_html(self):
        self.write_env("MIRROR_RICH=0\n")               # later key wins
        self.write_transcript(CH(), A(T("проза **b**")))
        calls, send = self.ok_sender()

        def boom_rich(*a, **k):
            raise AssertionError("rich sender used with MIRROR_RICH=0")

        self.assertEqual(
            tm.run(self.payload(), send_func=send, rich_send_func=boom_rich),
            "mirror")
        self.assertEqual(len(calls), 1)
        self.assertIn("<b>b</b>", calls[0][0])          # legacy HTML render

    def test_thread_id_forwarded_to_rich(self):
        # topic parsed from the inbound channel tag -> forwarded to rich send
        self.write_transcript(CH(thread_id=555), A(T("проза")))
        hc, rc, hs, rs = self.senders()
        tm.run(self.payload(), send_func=hs, rich_send_func=rs)
        self.assertEqual(rc[0][1], 555)

    def test_idempotent_after_hybrid_delivery(self):
        self.write_transcript(CH(), A(T("проза\n\n```\ncode\n```")))
        hc, rc, hs, rs = self.senders()
        self.assertEqual(
            tm.run(self.payload(), send_func=hs, rich_send_func=rs), "mirror")
        self.assertEqual(
            tm.run(self.payload(), send_func=hs, rich_send_func=rs),
            "idempotent")
        self.assertEqual(len(rc), 1)
        self.assertEqual(len(hc), 1)

    def test_no_mark_on_partial_failure_then_retry(self):
        # rich ok, code (HTML) fails -> whole turn unledgered -> retry works
        self.write_transcript(CH(), A(T("проза один\n\n```\ncode\n```")))

        def rich_ok(md, cfg, thread_id=None):
            return tm.SendResult(True, 200, "", 1)

        orig_sleep = time.sleep
        tm.time.sleep = lambda s: None
        try:
            def html_fail(html, cfg, plain=False):
                return tm.SendResult(False, 500, "server error")

            self.assertEqual(
                tm.run(self.payload(), send_func=html_fail,
                       rich_send_func=rich_ok), "mirror-failed")
        finally:
            tm.time.sleep = orig_sleep
        st = self.read(tm.STATE_PATH)
        self.assertNotIn("a1#0", st)                    # keys NOT marked
        hc, rc, hs, rs = self.senders()
        self.assertEqual(
            tm.run(self.payload(), send_func=hs, rich_send_func=rs), "mirror")

    def test_dry_run_prints_rich_and_code_segments(self):
        self.write_transcript(CH(), A(T("проза\n\n```python\nx=1\n```")))
        buf = io.StringIO()

        def boom(*a, **k):
            raise AssertionError("send called in dry-run")

        with contextlib.redirect_stdout(buf):
            dec = tm.run(self.payload(), send_func=boom, rich_send_func=boom,
                         dry=True)
        self.assertEqual(dec, "mirror-dry")
        out = buf.getvalue()
        self.assertIn("[RICH]", out)
        self.assertIn("[CODE python]", out)
        # order preserved: rich header appears before the code header
        self.assertLess(out.index("[RICH]"), out.index("[CODE python]"))
        self.assertIn("проза", out)
        self.assertIn("x=1", out)


class TestInterimRich(RichBase):
    def test_interim_hybrid_routing(self):
        self.write_transcript(
            CH("задача"),
            A(T("смотрю логи\n\n```\ntail -f x\n```"), uuid="a1"),
            A(TU("Bash", command="ls"), uuid="a2"),
            A(T("финальный ответ"), uuid="a5"),
        )
        hc, rc, hs, rs = self.senders()
        dec = tm.run(self.payload(hook_event_name="PostToolUse"),
                     send_func=hs, rich_send_func=rs)
        self.assertEqual(dec, "interim")
        self.assertTrue(any("смотрю логи" in m for m, _ in rc))
        self.assertIn(tm.INTERIM_PREFIX, rc[0][0])       # ⚙️ on first rich
        self.assertTrue(any("tail -f x" in h for h, _ in hc))
        self.assertTrue(all("финальный ответ" not in m for m, _ in rc))

    def test_interim_rich_idempotent_then_stop(self):
        turn = [
            CH("задача"),
            A(T("нарация раз"), uuid="a1"),
            A(TU("Bash", command="ls"), uuid="a2"),
            A(T("финал"), uuid="a5"),
        ]
        self.write_transcript(*turn)
        hc, rc, hs, rs = self.senders()
        self.assertEqual(
            tm.run(self.payload(hook_event_name="PostToolUse"),
                   send_func=hs, rich_send_func=rs), "interim")
        self.assertEqual(
            tm.run(self.payload(hook_event_name="PostToolUse"),
                   send_func=hs, rich_send_func=rs), "interim-empty")
        n_rich = len(rc)
        self.assertEqual(
            tm.run(self.payload(), send_func=hs, rich_send_func=rs), "mirror")
        # Stop pass delivered the final answer as a NEW rich message
        self.assertIn("финал", rc[-1][0])
        self.assertGreater(len(rc), n_rich)


# ============================================================ reply-to-origin
class TestDestination(Base):
    """resolve_destination(raw, payload, env) parses the LAST inbound channel
    tag from the JSONL bytes (escaped quotes) and returns (chat_id, thread)."""

    def test_group_negative_chat_id(self):
        raw = jsonl(CH(chat_id="-1001111111111"), A(T("ответ")))
        cid, tid = tm.resolve_destination(
            raw, {}, {"MIRROR_CHAT_ID": "111111111"})
        self.assertEqual(cid, "-1001111111111")       # group wins over env
        self.assertIsNone(tid)

    def test_dm_positive_chat_id(self):
        raw = jsonl(CH(chat_id="111111111"), A(T("ответ")))
        cid, tid = tm.resolve_destination(raw, {}, {"MIRROR_CHAT_ID": "999"})
        self.assertEqual(cid, "111111111")
        self.assertIsNone(tid)

    def test_thread_id_parsed(self):
        raw = jsonl(CH(chat_id="-100777", thread_id=88), A(T("ответ")))
        cid, tid = tm.resolve_destination(raw, {}, {})
        self.assertEqual(cid, "-100777")
        self.assertEqual(tid, 88)

    def test_last_inbound_wins(self):
        # two inbound messages in the tail -> the MOST RECENT is the target
        raw = jsonl(CH(chat_id="-100111", uuid="u1"), A(T("a"), uuid="a1"),
                    CH(chat_id="-100222", uuid="u2"), A(T("b"), uuid="a2"))
        cid, _ = tm.resolve_destination(raw, {}, {})
        self.assertEqual(cid, "-100222")

    def test_assistant_echoed_tag_never_hijacks(self):
        # a LATER assistant message literally reproduces a channel tag with a
        # bogus chat_id -> routing must stay on the real prior inbound.
        echo = ('вот пример: <channel source="plugin:ozon-bridge:ozon-bridge" '
                'chat_id="999999" message_id="1">образец</channel> — конец')
        raw = jsonl(CH(chat_id="-100333", uuid="u1"),
                    A(T(echo), uuid="a1"))
        cid, _ = tm.resolve_destination(raw, {}, {"MIRROR_CHAT_ID": "111"})
        self.assertEqual(cid, "-100333")
        self.assertNotEqual(cid, "999999")

    def test_assistant_echo_only_falls_back(self):
        # ONLY an assistant echo, no genuine inbound -> fallback, not the echo
        echo = ('<channel source="plugin:ozon-bridge:ozon-bridge" '
                'chat_id="999999">образец</channel>')
        raw = jsonl(U("консоль"), A(T(echo), uuid="a1"))
        cid, _ = tm.resolve_destination(raw, {}, {"MIRROR_CHAT_ID": "111"})
        self.assertEqual(cid, "111")
        self.assertNotEqual(cid, "999999")

    def test_no_tag_falls_back_to_mirror_chat_id(self):
        raw = jsonl(U("консольный ввод"), A(T("ответ")))   # no channel tag
        cid, tid = tm.resolve_destination(
            raw, {"message_thread_id": 9}, {"MIRROR_CHAT_ID": "555"})
        self.assertEqual(cid, "555")                   # env fallback
        self.assertEqual(tid, 9)                        # payload thread

    def test_no_raw_falls_back(self):
        cid, tid = tm.resolve_destination(None, {}, {"MIRROR_CHAT_ID": "42"})
        self.assertEqual(cid, "42")
        self.assertIsNone(tid)


class TestRunReplyToOrigin(RichBase):
    def test_run_replies_to_group_not_mirror_chat_id(self):
        # env MIRROR_CHAT_ID=111111111, but inbound came from a group
        self.write_transcript(CH(chat_id="-1001111111111"), A(T("проза")))
        seen = {}

        def html_send(html, cfg, plain=False):
            seen["html_chat"] = cfg.chat_id
            return tm.SendResult(True, 200, "", 1)

        def rich_send(md, cfg, thread_id=None):
            seen["rich_chat"] = cfg.chat_id
            seen["rich_thread"] = thread_id
            return tm.SendResult(True, 200, "", 1)

        self.assertEqual(
            tm.run(self.payload(), send_func=html_send,
                   rich_send_func=rich_send), "mirror")
        self.assertEqual(seen["rich_chat"], "-1001111111111")
        self.assertIsNone(seen["rich_thread"])

    def test_run_replies_to_dm(self):
        self.write_transcript(CH(chat_id="111111111"), A(T("проза")))
        seen = {}

        def rich_send(md, cfg, thread_id=None):
            seen["chat"] = cfg.chat_id
            return tm.SendResult(True, 200, "", 1)

        tm.run(self.payload(), send_func=self.senders()[2],
               rich_send_func=rich_send)
        self.assertEqual(seen["chat"], "111111111")

    def test_thread_flows_to_rich_and_html(self):
        # a topic in the tag reaches BOTH senders (rich param + cfg.thread_id
        # read by the HTML/code path)
        self.write_transcript(
            CH(chat_id="-100999", thread_id=7),
            A(T("проза\n\n```\ncode\n```")))
        seen = {}

        def html_send(html, cfg, plain=False):
            seen["html_chat"] = cfg.chat_id
            seen["html_thread"] = cfg.thread_id
            return tm.SendResult(True, 200, "", 1)

        def rich_send(md, cfg, thread_id=None):
            seen["rich_thread"] = thread_id
            return tm.SendResult(True, 200, "", 1)

        self.assertEqual(
            tm.run(self.payload(), send_func=html_send,
                   rich_send_func=rich_send), "mirror")
        self.assertEqual(seen["rich_thread"], 7)        # rich param
        self.assertEqual(seen["html_chat"], "-100999")  # code segment dest
        self.assertEqual(seen["html_thread"], 7)        # HTML path topic

    def test_interim_replies_to_origin(self):
        self.write_transcript(
            CH(chat_id="-100555", thread_id=3),
            A(T("нарация раз"), uuid="a1"),
            A(TU("Bash", command="ls"), uuid="a2"),
            A(T("финал"), uuid="a5"),
        )
        seen = {}

        def rich_send(md, cfg, thread_id=None):
            seen["chat"] = cfg.chat_id
            seen["thread"] = thread_id
            return tm.SendResult(True, 200, "", 1)

        dec = tm.run(self.payload(hook_event_name="PostToolUse"),
                     send_func=self.senders()[2], rich_send_func=rich_send)
        self.assertEqual(dec, "interim")
        self.assertEqual(seen["chat"], "-100555")
        self.assertEqual(seen["thread"], 3)

    def test_run_ignores_assistant_echoed_tag(self):
        # end-to-end: assistant trailing text quotes a literal channel tag with
        # a bogus chat_id -> mirror still routes to the real inbound group.
        echo = ('готово, см пример '
                '<channel source="plugin:ozon-bridge:ozon-bridge" '
                'chat_id="999999">x</channel> — конец')
        self.write_transcript(CH(chat_id="-1001111111111"), A(T(echo)))
        seen = {}

        def rich_send(md, cfg, thread_id=None):
            seen["chat"] = cfg.chat_id
            return tm.SendResult(True, 200, "", 1)

        self.assertEqual(
            tm.run(self.payload(), send_func=self.senders()[2],
                   rich_send_func=rich_send), "mirror")
        self.assertEqual(seen["chat"], "-1001111111111")

    def test_no_inbound_tag_run_falls_back(self):
        # missing transcript -> resolve_destination falls back to
        # MIRROR_CHAT_ID (env) + payload thread; _fallback delivers there.
        self.write_env("MIRROR_RICH=0\nMIRROR_FORCE=1\n")
        p = self.payload(
            transcript_path=os.path.join(self.dir, "nope.jsonl"),
            last_assistant_message="fallback prose")
        seen = {}

        def send(html, cfg, plain=False):
            seen["chat"] = cfg.chat_id
            return tm.SendResult(True, 200, "", 1)

        self.assertEqual(tm.run(p, send_func=send), "mirror-fallback")
        self.assertEqual(seen["chat"], "111111111")     # env fallback


class TestStopGate(unittest.TestCase):
    """stop_gate.py: only the session that talks to the channel takes the flag."""

    def gate(self, d, *objs):
        path = os.path.join(d, "t.jsonl")
        with open(path, "wb") as f:
            f.write(jsonl(*objs))
        return subprocess.run(
            [sys.executable, os.path.join(HOOKS, "stop_gate.py")],
            input=json.dumps({"transcript_path": path}).encode(),
            env=dict(os.environ, OZON_BRIDGE_STATE_DIR=d),
            capture_output=True, timeout=30).stdout

    def test_other_session_leaves_the_flag(self):
        d = tempfile.mkdtemp(prefix="tm_test_")
        flag = os.path.join(d, "stop.flag")
        with open(flag, "w") as f:
            f.write("1")
        tag = CH()["message"]["content"]
        quoted = U([{"type": "tool_result", "content": tag}], toolUseResult={})
        self.assertEqual(self.gate(d, U("вопрос"), A(T(tag)), quoted), b"")
        self.assertTrue(os.path.exists(flag))
        self.assertIn(b"deny", self.gate(d, CH(), A(T("ответ"))))
        self.assertFalse(os.path.exists(flag))
        with open(flag, "w") as f:
            f.write("1")
        os.utime(flag, (1, 1))                 # stale: anyone removes it
        self.assertEqual(self.gate(d, U("вопрос")), b"")
        self.assertFalse(os.path.exists(flag))


if __name__ == "__main__":
    unittest.main(verbosity=2)

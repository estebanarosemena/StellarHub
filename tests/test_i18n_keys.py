"""Every sentence the interface translates exists in every language, and translations keep the key's {placeholders}
and inline tags: SH.t('…') / SH.tc('ctx', '…') and the files' own aliases of them (t, T, _t, tr, tc, _tc) called
with a literal string, plus the static HTML's data-t / data-t-attr text. Keys built at run time (t(x.label)) are
not seen here; a missing entry would only show in English, never break anything, but it is still a bug."""
import glob
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(ROOT, "stellarhub", "ui")
LANGS = ["es", "pt", "it", "fr", "zh", "ja", "ru", "uk", "vi"]
STR = r"""('(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*"|`(?:[^`\\$]|\\.|\$(?!\{))*`)"""
ESC = {"n": "\n", "'": "'", '"': '"', "`": "`", "\\": "\\", "t": "\t"}
# An alias of SH.t, also as the second name of one declaration (const T = SH.tele, t = SH.t;), and a one-context
# wrapper of SH.tc, with one or two parameters (const TC = s => SH.tc('remover', s);).
ALIAS_T = r"(?:\b(?:const|let)\s+|,\s*)(\w+)\s*=\s*SH\.t\s*[;,]"
ALIAS_TC = r"(?:\b(?:const|let)\s+|,\s*)(\w+)\s*=\s*(?:\(\s*\w+(?:\s*,\s*\w+)?\s*\)|\w+)\s*=>\s*SH\.tc\(\s*'(\w+)'"


def unquote(s):
    b = s[1:-1]
    b = re.sub(r"\\u\{([0-9a-fA-F]+)\}", lambda m: chr(int(m.group(1), 16)), b)
    b = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), b)
    return re.sub(r"\\(.)", lambda m: ESC.get(m.group(1), m.group(1)), b)


def strip_comments(src):
    """Comments out (their examples are not real keys), lines kept so the line numbers still match."""
    src = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), src, flags=re.S)
    return re.sub(r"(^|[\s;{}])//[^\n]*", lambda m: m.group(1), src)


def dictionary(lang):
    d = {}
    for f in sorted(glob.glob(os.path.join(UI, "i18n", lang, "*.json"))):
        with open(f, encoding="utf-8") as fh:
            d.update(json.load(fh))
    return d


def uses():
    """(file, line, context or None, key) for every literal key."""
    out = []
    for f in glob.glob(os.path.join(UI, "js", "**", "*.js"), recursive=True):
        with open(f, encoding="utf-8") as fh:
            src = strip_comments(fh.read())
        names = {"SH.t": None}
        for m in re.finditer(ALIAS_T, src):
            names[m.group(1)] = None
        for m in re.finditer(ALIAS_TC, src):
            names[m.group(1)] = m.group(2)
        for n, ctx in names.items():
            for m in re.finditer(r"(?<![\w.$])" + re.escape(n) + r"\(\s*" + STR, src):
                out.append((f, src.count("\n", 0, m.start()) + 1, ctx, unquote(m.group(1))))
        for m in re.finditer(r"SH\.tc\(\s*'(\w+)',\s*" + STR, src):
            out.append((f, src.count("\n", 0, m.start()) + 1, m.group(1), unquote(m.group(2))))
    for f in glob.glob(os.path.join(UI, "*.html")):
        with open(f, encoding="utf-8") as fh:
            src = fh.read()
        for m in re.finditer(r"<(\w+)([^>]*\sdata-t(?:\s|>|=)[^>]*)>([^<]+)</\1>", src):
            out.append((f, src.count("\n", 0, m.start()) + 1, None, m.group(3).strip()))
        for m in re.finditer(r"<\w+([^>]*data-t-attr=\"([^\"]+)\"[^>]*)>", src):
            for a in m.group(2).split():
                v = re.search(r"\s" + re.escape(a) + r"=\"([^\"]*)\"", m.group(1))
                if v:
                    out.append((f, src.count("\n", 0, m.start()) + 1, None, v.group(1)))
    return out


def py_uses():
    """The engine's literal keys: tr('…'), tc('ctx', '…'), privacy's _L('…') and the Scheduled Tasks log's _m('…')
    (shown through SH.tc('autopilot', …))."""
    import ast
    out = []
    for f in glob.glob(os.path.join(ROOT, "stellarhub", "**", "*.py"), recursive=True):
        with open(f, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call) or not n.args:
                continue
            name = n.func.id if isinstance(n.func, ast.Name) else n.func.attr if isinstance(n.func, ast.Attribute) else None
            a = [x.value if isinstance(x, ast.Constant) and isinstance(x.value, str) else None for x in n.args[:2]]
            if name in ("tr", "_L") and a[0] is not None:
                out.append((f, n.lineno, None, a[0]))
            elif name == "_m" and a[0] is not None:
                out.append((f, n.lineno, "autopilot", a[0]))
            elif name == "tc" and len(a) > 1 and a[0] is not None and a[1] is not None:
                out.append((f, n.lineno, a[0], a[1]))
    return out


PH = lambda s: sorted(set(re.findall(r"\{(\w+)\}", s)))
TAGS = lambda s: sorted(re.findall(r"</?[a-zA-Z]+[^>]*>", s))


class Keys(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.uses = uses()
        cls.dicts = {lang: dictionary(lang) for lang in LANGS}

    def test_the_scan_finds_the_keys(self):
        self.assertGreater(len(self.uses), 3000)

    def test_every_alias_form_is_seen(self):
        """The forms the files use (home.js, shell.js, pcfit.js, remover.js), and SH.tele is not SH.t."""
        t = lambda s: [m.group(1) for m in re.finditer(ALIAS_T, s)]
        tc = lambda s: [m.groups() for m in re.finditer(ALIAS_TC, s)]
        self.assertEqual(t("const t = SH.t;"), ["t"])
        self.assertEqual(t("const T = SH.tele, t = SH.t;"), ["t"])
        self.assertEqual(t("  const st = S(), t = SH.t;"), ["t"])
        self.assertEqual(t("const t = SH.t, tc = (s, v) => SH.tc('pcfit', s, v);"), ["t"])
        self.assertEqual(tc("const t = SH.t, tc = (s, v) => SH.tc('pcfit', s, v);"), [("tc", "pcfit")])
        self.assertEqual(tc("const TC = s => SH.tc('remover', s);"), [("TC", "remover")])
        self.assertEqual(tc("const _tc = (s, vars) => SH.tc('monitor', s, vars);"), [("_tc", "monitor")])
        for f, ln, ctx, k in self.uses:          # the keys behind those aliases are read
            if f.endswith(os.path.join("js", "home.js")) and ctx is None:
                break
        else:
            self.fail("home.js's t('…') keys are not read")

    def test_every_literal_key_is_translated(self):
        for lang, d in self.dicts.items():
            missing = sorted({f"{os.path.relpath(f, UI)}:{ln} {k!r}" for f, ln, ctx, k in self.uses
                              if re.search(r"[A-Za-z]", k) and not ((ctx and d.get(ctx + "|" + k)) or d.get(k))})
            self.assertEqual(missing, [], lang)

    def test_every_engine_message_is_translated(self):
        found = py_uses()
        self.assertGreater(len(found), 500)
        for lang, d in self.dicts.items():
            missing = sorted({f"{os.path.relpath(f, ROOT)}:{ln} {k!r}" for f, ln, ctx, k in found   # ('{error}' alone has no words)
                              if re.search(r"[A-Za-z]", re.sub(r"\{\w+\}", "", k)) and not ((ctx and d.get(ctx + "|" + k)) or d.get(k))})
            self.assertEqual(missing, [], lang)

    def test_one_translation_per_key(self):
        """The page merges every area into one dictionary (in i18n.js's AREAS order) and the engine in file-name order,
        so a key two areas translate differently gets whichever comes last, everywhere: optimizer.json's "Open" (the
        state, "Abierto") turned every Open button of the app (Settings, the palette, Privacy) into "Abierto". A word
        that needs two meanings takes a context key (optimizer|Open, read with SH.tc)."""
        for lang in LANGS:
            seen, bad = {}, []
            for f in sorted(glob.glob(os.path.join(UI, "i18n", lang, "*.json"))):
                with open(f, encoding="utf-8") as fh:
                    for k, v in json.load(fh).items():
                        area = os.path.basename(f)[:-5]
                        if k in seen and seen[k][1] != v:
                            bad.append(f"{k!r}: {seen[k][0]} {seen[k][1]!r} / {area} {v!r}")
                        seen.setdefault(k, (area, v))
            self.assertEqual(bad, [], lang)

    def test_shell_has_its_own_always_never(self):
        """Settings' Lighter effects (Always / Never) is translated in shell.json in every language, not borrowed from
        another area's file."""
        for lang in LANGS:
            with open(os.path.join(UI, "i18n", lang, "shell.json"), encoding="utf-8") as fh:
                d = json.load(fh)
            self.assertTrue(d.get("Always") and d.get("Never"), lang)

    def test_translations_keep_placeholders_and_tags(self):
        for lang, d in self.dicts.items():
            bad = []
            for k, v in d.items():
                if not isinstance(v, str):
                    bad.append(k)
                    continue
                key = k.split("|", 1)[1] if re.match(r"^\w+\|", k) else k
                if v and (PH(key) != PH(v) or TAGS(key) != TAGS(v)):
                    bad.append(k)
            self.assertEqual(bad, [], lang)

    def test_every_language_has_flag_and_engine_code(self):
        """Every language in i18n.js has an SVG flag in shell.js (the language picker draws one for each) and the
        same code, in the same order, in stellarhub/i18n.py."""
        from stellarhub import i18n as py_i18n
        with open(os.path.join(UI, "js", "i18n.js"), encoding="utf-8") as fh:
            js_codes = re.findall(r"\['([a-z]{2})'", re.search(r"const LANGS = \[(.*?)\];", fh.read(), re.S).group(1))
        with open(os.path.join(UI, "js", "shell.js"), encoding="utf-8") as fh:
            flags = re.search(r"const FLAGS = \{(.*?)\n\};", fh.read(), re.S).group(1)
        self.assertEqual(js_codes, list(py_i18n.CODES))
        self.assertEqual(sorted(re.findall(r"^\s*([a-z]{2}):\s*\(\)\s*=>", flags, re.M)), sorted(js_codes))
        self.assertEqual(LANGS, js_codes[1:])


if __name__ == "__main__":
    unittest.main()

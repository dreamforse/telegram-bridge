"""Language of one bot (HUB_LANG): English texts are in the code, the other languages in catalogues keyed by the English text."""
import lang_ru

CATALOGUES = {"ru": lang_ru}


def N(text):
    """Mark a text that is translated later, where it is shown."""
    return text


class Lang:
    """t("text") or t("%d file", "%d files", n). A text that is not in the catalogue stays English."""
    def __init__(self, code=None):
        code = (code or "").strip().lower()[:2]          # ru, RU, ru_RU
        self.code = code if code in CATALOGUES else "en"
        self.book = CATALOGUES.get(self.code)

    def __call__(self, text, many=None, n=1):
        if many is None:
            return self.book.TEXTS.get(text, text) if self.book else text
        if self.book and many in self.book.TEXTS:
            return self.book.TEXTS[many][self.book.plural(n)]
        return text if n == 1 else many


EN = Lang()


def every(text):
    """The text in all languages: names made before the language was changed."""
    return [text] + [c.TEXTS[text] for c in CATALOGUES.values() if text in c.TEXTS]

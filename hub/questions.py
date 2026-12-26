"""The questions of the sessions to the owner, as functions without Telegram: the part of an answer that asks (split()), what it asks
(ask()), and what the owner has answered by numbers (parse_answers())."""
import re

from groups import rich_plain

LONG = 900                # characters: a longer answer does not fit on the screen of a phone
PART = 1500               # the longest question that gets a message of its own
ADVICE = re.compile(r"\b(?:рекоменд|совету)|\bi(?: would|.d)? (?:recommend|suggest|advise)\b|\brecommended\b|\bmy advice\b", re.I)
CHOICE = re.compile(r"\b(?:или|либо|or)\b", re.I)
WHICH = re.compile(r"\b(?:кто|кого|кому|кем|что|чего|чем|как|какой|какая|какое|какие|какую|каких|каким|когда|сколько|где|куда|откуда|зачем|почему|"
                   r"which|what|who|whom|when|where|why|how)\b", re.I)
TELL = re.compile(r"\b(?:ответ|назов|назв|выбер|выбра|реши|решен|напиш|напис|скаж|сказа|подтверд|уточн|жду|choose|pick|tell|answer|reply|confirm|decide|say|name)", re.I)
SOON = re.compile(r"срочн|\bсегодня\b|\bдо \d{1,2}[:.]\d\d|\bдо (?:конца дня|вечера|ночи|утра)\b|\burgent|\basap\b|\btoday\b|\btonight\b", re.I)
IDLE = re.compile(r"\W*(?:чем (?:займ|могу|помочь)|что (?:делаем|сделать|дальше)|how can i help|what (?:would you like|shall we|can i|should we work))", re.I)
WAITS = re.compile(r"needs input|\bжд(?:у|ём|ут|ёт|ет) (?:от )?(?:ваш|вас|тво|теб)|\bжд(?:у|ём) (?:\w+ ){0,2}(?:слов|ответ|решени|[«\"]?да\b)|\bнуж(?:ен|на|но|ны) (?:\w+ ){0,2}(?:от (?:вас|тебя)|ваш|тво)|\bза (?:вами|тобой)\b|"
                   r"(?:^|[.!?:*] ?)от (?:вас|тебя)\b|\bбез (?:вашего|твоего) |\bвопрос\w* к (?:вам|тебе)\b|\b(?:напишите?|скажите?|ответ[ьи]т?е?) мне\b|"
                   r"(?:^|[.!?:*] ?)(?:решите?|подтвердите?|выберите?|разрешите)\b|waiting for you|\bi need (?:your|you to)|\blet me know\b|\btell me\b|"
                   r"\b(?:совету|рекоменду)\w+ [«\"]?да\b|\bi (?:recommend|suggest|advise) [\"“]?yes\b|\bplease (?:confirm|decide|choose|approve)|\byour (?:decision|approval|call)\b", re.I | re.M)
TITLE = re.compile(r"\W*(?:[^\n]{0,40}\bвопрос|(?:что )?нужн\w+ (?:\w+ ){0,2}(?:от )?(?:вас|тебя|ваш|тво)|(?:от )?(?:вас|тебя)[^\n.:]{0,30} нужн|жд[уёеа]\w* (?:от )?(?:ваш|вас|тво|теб)|"
                   r"(?:что )?(?:остал\w+ )?за (?:вами|тобой)|[^\n]{0,40}\bquestions?\b|(?:needed|what i need) from you|i need (?:your|you to)|waiting for you)", re.I)
AGAIN = re.compile(r"\bвыше\b|\bв силе\b|\bне (?:изменил|поменял)|\bнов\w+ вопрос\w* (?:к \w+ )?нет\b|\b(?:из|в) прошл\w+ (?:отч[её]т|сообщени|ответ)|"
                   r"\babove\b|\bstill stand|\bunchanged\b|\bno new question|\bhave not changed\b", re.I)
WHOLE = re.compile(r"\b(?:все|всё) (?:\w+ ){0,3}(?:вопрос\w*|решени\w*)\b[^.!?]{0,60}\b(?:списк\w*|список|вместе|ниже|здесь)\b|\ball (?:\w+ ){0,2}questions\b[^.!?]{0,60}\b(?:list|below|here|together)\b|"
                   r"\bэтот список заменяет\b|\bthis list replaces\b", re.I)
ITEM = re.compile(r"\s*(?:[-*+]|\d{1,3}[.)])\s")


def flat(text):
    return " ".join(str(text or "").split())


def short(text, size):
    text = flat(text)
    return text if len(text) <= size else text[:size].rsplit(" ", 1)[0].rstrip(" ,;:.—-") + "…"


def stems(text):
    """The beginnings of the words: another form of a word is still the same word."""
    return {w[:5] for w in re.findall(r"\w{3,}", str(text or "").lower())}


def alike(a, b):
    """The same question again, perhaps in other words?"""
    one, two = stems(a), stems(b)
    return bool(flat(a)) and (flat(a) == flat(b) or len(one & two) >= max(4, 0.6 * min(len(one), len(two))))


# ---- the question in an answer ----------------------------------------------------
def blocks(text):
    """Markdown -> [(start, end)] of the parts that must stay together: a paragraph, a list with all its points, a table, code."""
    out, at, code, listed = [], 0, False, False
    for line in text.splitlines(keepends=True):
        end, blank = at + len(line), not line.strip() and not code
        if line.lstrip().startswith("```"):
            code = not code
        if blank:
            if out and out[-1][1] is None:
                out[-1][1] = at
        elif out and out[-1][1] is None:
            listed = listed or bool(ITEM.match(line))
        elif out and listed and (ITEM.match(line) or line[0] in " \t"):         # the next point after an empty line
            out[-1][1] = None
        else:
            out.append([at, None])
            listed = bool(ITEM.match(line))
        at = end
    if out and out[-1][1] is None:
        out[-1][1] = at
    return out


def asking(text):
    """Does this part of an answer ask the owner something? Not a question mark in code, in a link, in a table or in the draft of a letter."""
    text = re.sub(r"(?s)```.*?(?:```|\Z)|`[^`\n]*`|\]\([^)\n]*\)|https?://\S+|(?m:^\s*[|>].*$)", " ", text)
    return "?" in text or bool(WAITS.search(text))


def place(text):
    """Where the questions at the end of an answer begin, or None if it asks nothing."""
    parts = blocks(text)
    hits = [i for i, (a, b) in enumerate(parts) if asking(text[a:b])]
    if not hits:
        return None
    first = hits[-1]
    while not TITLE.match(text[parts[first][0]:]):               # the questions right before belong to it, up to "What I need from you:"
        back = next((i for i in (first - 1, first - 2) if i in hits), None)
        if back is None or back == first - 2 and parts[first - 1][1] - parts[first - 1][0] > 250 or len(text) - parts[back][0] > PART:
            break
        first = back
    while first > 0:                         # the heading of the questions, or the line that begins with them
        line = text[parts[first - 1][0]:parts[first - 1][1]].strip()
        if "\n" in line or len(line) > 160 or not (line.endswith((":", ":**")) or re.fullmatch(r"#+ .*|\*\*[^*]+\*\*", line)):
            break
        first -= 1
    return parts[first][0]


def split(text):
    """-> (report, question, does it ask). An app shows a long message from its top and marks it only as a whole. So the question at the end of a
    long answer goes in a message of its own: there is something to link to, and the buttons stand right under it."""
    at = place(text)
    if at is None or len(text) < LONG or len(text) - at > PART or len(text[:at].strip()) < 300 or "<details" in text:
        return "", text, at is not None
    return text[:at].rstrip(), text[at:].strip(), True


def bare(text):
    """Markdown -> the words in one line."""
    return flat(re.sub(r"(?m)\*\*|`|^\s*(?:#+|>|[-*+]|\d{1,3}[.)])\s+", "", str(text or "")))


def sentences(text):
    """"Until 30.12: …" is one sentence."""
    return re.split(r"(?<=[.!?…»\")*])\s+(?=[^\Wa-zа-яё_]|[«\"(—–*`-])", text)


def asked(text):
    """The sentences with a question mark."""
    return [x for x in sentences(text) if "?" in x]


def mark(text):
    """Highlight the questions in a message: ==text== is a marker in the Markdown of Telegram. Nothing else is changed, and a sentence whose own
    markup would be cut stays as it is."""
    if "==" in text:
        return text
    whole = lambda x: "$" not in x and all(x.count(m) % 2 == 0 for m in ("**", "`", "~~", "||", "__")) and x.count("[") == x.count("]") and x.count("(") == x.count(")") and "](" not in re.sub(
        r"\[[^\]]*\]\([^)\s]*\)", "", x)
    out, code, left = [], False, 12
    for line in text.split("\n"):
        code = code != line.lstrip().startswith("```")
        head = re.match(r"\s*(?:[-*+]\s+|\d{1,3}[.)]\s+)?", line)[0]
        if code or line.lstrip().startswith(("|", ">", "#", "```")) or "?" not in line or not asking(line):
            out.append(line)
            continue
        parts = sentences(line[len(head):])
        for i, x in enumerate(parts):
            bare_x = re.sub(r"`[^`]*`|\]\([^)]*\)|https?://\S+", "", x)
            if left and "?" in bare_x and whole(x) and len(x) < 700:
                parts[i], left = "==%s==" % x.strip(), left - 1
        out.append(head + " ".join(parts) if any(x.startswith("==") for x in parts) else line)
    asks = [i for i, x in enumerate(out) if "==" in x]
    code = False
    for i, line in enumerate(out if not asks else []):           # "Only your yes is needed.": a question without its mark
        code = code != line.lstrip().startswith("```")
        head = re.match(r"\s*(?:[-*+]\s+|\d{1,3}[.)]\s+)?", line)[0]
        parts = sentences(line[len(head):])
        k = next((k for k, x in enumerate(parts) if (WAITS.search(x) or TITLE.match(x)) and whole(x) and len(x) < 400), None)
        if k is not None and not code and not line.lstrip().startswith(("|", ">", "#", "```")):
            parts[k] = "==%s==" % parts[k].strip()
            return "\n".join(out[:i] + [head + " ".join(parts)] + out[i + 1:])
    if len(asks) == 1 and "==" not in text and ITEM.match(out[asks[0]]):         # "May I: 1. … 2. …?": the question is the line that begins with it
        i = asks[0]
        while i > 0 and (not out[i].strip() or ITEM.match(out[i]) or out[i][:1] in " \t"):
            i -= 1
        lead = out[i].strip()
        if lead.endswith((":", ":**")) and whole(lead) and not lead.startswith(("#", "|", ">")):
            out[asks[0]] = out[asks[0]].replace("==", "")
            out[i] = "==%s==" % lead
    return "\n".join(out)


def excerpt(words, size, link, plain):
    """The words of a session for the list. The questions in them are links, the rest is plain. link, plain: text -> Markdown"""
    parts = sentences(words)
    first = next((i for i, x in enumerate(parts) if "?" in x), 0)
    before, out = " ".join(parts[:first]), []
    if len(before) > 130:                    # its heading and what it is about; or for "Shall I add it?" the words right before
        before = short(before, 130) if ":" in before[:60] else "…" + before[-120:].split(" ", 1)[-1] if len(parts[first]) < 40 else ""
    title = re.match(r"([^:?]{3,70}:)\s+(?=[^\Wa-zа-яё_]|[«\"])", parts[first])
    if title:                                # "What I need from you: Start today?"
        before, parts[first] = (before + " " + title[1]).strip(), parts[first][title.end():]
    out, room = [plain(before)] if before else [], size - len(before)
    for i, x in enumerate(parts[first:]):
        if i and room < 30:
            out.append("…")
            break
        cut = short(x, max(room, 120) if not i else room)
        out.append(link(cut) if "?" in x or not i else plain(cut))
        room -= len(cut) + 1
        if cut != flat(x):
            break
    return " ".join(out)


def texts(blocks):
    """The paragraphs of a message as Telegram has stored it. A reply can quote them only with the same formatting."""
    out = []
    for b in blocks or []:
        out += [b["text"]] if b.get("type") in ("paragraph", "heading") and b.get("text") else []
        for i in b.get("items") or [] if b.get("type") == "list" else []:
            out += texts(i.get("blocks"))
    return out


def best(rich, needs, words=""):
    """The paragraph that holds the question: the first one with a question mark that belongs to it, or the one that is most like it. Or None."""
    want, known = stems(needs + " " + words), [(x, stems(rich_plain(x))) for x in rich or [] if 0 < len(rich_plain(x)) < 1000]
    asks = [x for x, has in known if "?" in rich_plain(x) and len(has & want) >= 0.6 * len(has)]
    like = max(known, key=lambda i: len(i[1] & stems(needs)), default=None)
    return asks[0] if asks else like and (like[0] if like[1] & stems(needs) else known[-1][0])


def ask(text, needs, note, waits):
    """What a session asks, or None. text: its last answer or the part with the question; needs, note: the question and the state of the work as
    Claude Code gives them; waits: Claude Code says that the session waits. Otherwise only a question with an advice next to it counts
    ("Shall I …? I recommend yes"): the session has ended with the result of its work, but the owner still has to answer."""
    part = text[place(text) or 0:] if asking(text) else ""
    rows = [x for x in (bare(x) for x in part.splitlines() if x.strip() and x.lstrip()[0] not in "|>") if x]
    if not waits and not any(ADVICE.search(x) or ADVICE.search(y) and "?" not in y for x, y in zip(rows, rows[1:] + [""]) if "?" in x):
        return None
    needs, note = bare(needs), bare(note)
    first = next((i for i, x in enumerate(rows) if "?" in x), 0)
    if first and not TITLE.match(rows[0]) and not rows[0].endswith(":"):
        rows = rows[first:]
    if rows and "?" in rows[0]:              # a paragraph can begin with something else
        rows[0] = rows[0][rows[0].index(asked(rows[0])[0]):]
    line = " ".join(x if i == len(rows) - 1 or x[-1] in ".,:;!?…" else x + (":" if i == 0 else ".") for i, x in enumerate(rows))
    words = re.sub(r"\s*(?:result|needs input|failed): .*", "", line) or needs or note or bare(text)[-300:]
    if not waits or not needs or needs.startswith("<"):
        needs = words
    if not words or not needs or IDLE.match(needs):
        return None
    if len(words) > 120 and not needs[:40] in words[:120] and SOON.search(note) and note[:40] not in words and not SOON.search(words[:200]):          # the deadline stands above the question
        words, note = note, ""
    news = stems(note) - stems(words)
    return {"needs": needs[:600], "words": words[:600], "note": note[:200] if len(news) > max(2, len(stems(note)) / 3) and not note.startswith("<") else "",
            "yes": button(needs, part), "hot": bool(SOON.search(short(words, 250) + " " + note)),
            "again": "?" not in part and bool(AGAIN.search(words)),          # "my questions above still stand": it asks nothing new
            "whole": bool(WHOLE.search(bare(part) or words))}                # "all open questions in one list": the older ones stand there too


def button(needs, part):
    """Which short answer fits: "advice" (do as you advise), "yes", "done" for something that the owner has to do, or None."""
    if ADVICE.search(needs) or ADVICE.search(part):
        return "advice"
    found = asked(bare(part)) or asked(needs)
    if not found:
        return None if TELL.search(needs[:60]) or not needs else "done"
    return None if len(found) > 1 or found[0].count("?") > 1 or CHOICE.search(found[0]) or WHICH.search(found[0]) else "yes"


def brief(text):
    """"Yes, do it": an answer to somebody and not a task for a new session."""
    return bool(re.fullmatch(r"(?i)\W*(?:да|нет|ок|ага|угу|давай|yes|no|ok|okay|sure|\+)(?:\W+\w+){0,3}\W*|[\s+✅❌👍👎👌\ufe0f]+", text.strip()))


def link(bot, topic, number):
    """A message of a private chat by its number in the account of the owner. tg:// needs one request less than https:// on Android."""
    return "tg://resolve?domain=%s&post=%d&thread=%d" % (bot, number, topic) if number else "https://t.me/%s/%d" % (bot, topic)


def next_number(last, used):
    """Short numbers for answers by hand. After 99 they begin again, without those in use."""
    for top in (99, 999):
        for i in range(1, top + 1):
            n = (last + i - 1) % top + 1
            if str(n) not in used:
                return n
    raise ValueError("too many questions")


# ---- the answers of the owner ----------------------------------------------------
# parse_answers() leaves single spaces and at most two line breaks, so that these expressions stay fast on any text
WORDS = re.compile(r"(?:да|нет|ок|ага|yes|no|ok)(?!\w)").pattern
FACE = r"[+✅❌👍👎👌]\ufe0f?[\U0001F3FB-\U0001F3FF]?"
SIGN = "(?:" + FACE + r"|\?|[-–—](?!\d))"
# 5 or 5-7; not 24.12, 10:07, 316960, and never the beginning of 2-3 days, 15-th or 8-917-123
ONE = r"\d{1,3}(?:[-–—]\d{1,3})?(?!\d)(?![.:]\d)(?![-–—](?!" + WORDS + r")\w)"
JOIN = re.compile(r" ?(?:,|&|\bи\b|\band\b) ?").pattern
LIST = ONE + "(?:" + JOIN + ONE + "){0,40}(?!" + JOIN + r"\d)"         # 1, 2 and 5-7, never a part of it
MARK = re.compile(r"(?:[-*•>] )?[(\[*]{0,3}(?:(?:по|на|п\.|пункт|вопрос|question) ?)?(?:№|\#)? ?[(\[*]{0,3}").pattern
ALSO = re.compile(r"(?:и|а|но|and|but) ").pattern
UNIT = re.compile(r"(?:шт|штук[аи]?|раза?|чел|человека?|день|дн|дня|дней|нед|недел[яиью]|недель|мес|месяц(?:а|ев)?|лет|года?|годов|ч|часа?|часов|мин|минут[аы]?|сек|"
                  r"секунд[аы]?|утра|вечера|ночи|числа|тыс|тысяч[аиу]?|млн|миллион\w*|млрд|миллиард\w*|процент\w*|руб|рубл\w+|р|доллар\w*|евро|кг|гр?|км|м|к|k|гб|мб|тб|gb|"
                  r"mb|tb|января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря|янв|фев|мар|апр|июн|июл|авг|сен|сент|окт|ноя|нояб|дек|days?|"
                  r"weeks?|months?|years?|hours?|minutes?|times?|pcs|am|pm|percent|thousand|million|dollars?|euros?|(?:jan|febr)(?:uary)?|feb|mar(?:ch)?|apr(?:il)?|may|june?|"
                  r"july?|aug(?:ust)?|(?:sept?|octo?|nov|dec)(?:em)?(?:ber)?)(?!\w)|[%₽$€]").pattern
# short answers one after another: "1 + 2 - 3 yes"
PAIR = re.compile(r"\s*(?:" + ALSO + ")?" + MARK + "(" + LIST + r")[)\]*]{0,3} ?(?:[).:=]{1,3} ?)?(" + SIGN + "|" + WORDS + r")(?:\s*[,;.]\s*|\s+|\Z)", re.I)
HEAD = re.compile(
    r"(?:\A|(?<=\n)|(?<=[,;.!?])(?=\s)|(?<=[+✅❌👍👎👌\ufe0f\U0001F3FB-\U0001F3FF])(?=\s)|(?<=(?<![^\W\d_])(?:да|ок|no|ok))(?=\s)|"
    r"(?<=(?<![^\W\d_])(?:нет|ага|yes))(?=\s))\s*(?:" + ALSO + r"(?=\d{1,3} ?(?:" + SIGN + "|" + WORDS + ")))?" + MARK + "(" + LIST + r")[)\]*]{0,3}"
    r"(?: ?(?=" + SIGN + r" ?(?:[,;.!?\n]|\Z))"                        # the sign is the whole answer
    r"| ?[).:=–—-]{1,3}\s*(?=\S)"                                     # "5: 2 disks"
    r"|(?: |\n+)(?!" + UNIT + r")(?=[^\s\d,;])|(?=" + SIGN + "|" + WORDS + r")|(?P<none>(?=\s*(?:[,;.]|\Z|\n))))", re.I)
SPACED = re.compile(r"\d [-–—] \d{1,3} ?[).:=]{0,3} ?" + WORDS, re.I)          # "1 - 4 yes": a range or two answers?
INTRO = re.compile(r"\A(?:мои )?(?:ответы?|answers?):\s*", re.I)
FIRST = re.compile(r"(?:(?:^|[\s,;.])" + WORDS + "|" + FACE + r")\s*\Z", re.I)                         # "yes 1, no 2"
HEADING = re.compile(r"(?:\A|[.;,\n] ?)[^\d\n:.;,]{1,60}:(?: ?|\n(?=" + ONE + JOIN + "))" + LIST + r" ?(?:[;.\n]|\Z|, ?(?!\d))", re.I)      # "Yes: 1, 2. No: 3"
INSIDE = re.compile(r"(?<![\w.,:№#-])(\d{1,3}) (?:не |not )?(?:" + FACE + "|" + WORDS + r"|(?:согласен|согласна|разрешаю|запрещаю|agree|approve|allow)(?!\w))", re.I)


def parse_answers(text, known):
    """What the owner has written in the topic of the digest: "1 yes, 2 no; 3-5 later". known: the numbers of all questions, also closed ones.
    -> {got: [(number, answer)], rest: the text before the first number, unknown: numbers in a list that do not exist, empty: numbers without
    an answer, twice: numbers whose answers were joined, inside: numbers in an answer that look like the next answer, unclear: more than one
    reading is possible, nothing may be sent}.
    The owner sees all of it before anything is sent."""
    text = re.sub(r"\n{3,}", "\n\n", re.sub(r" ?\n ?", "\n", re.sub(r"[^\S\n]+", " ", text))).strip()
    text = INTRO.sub("", text)
    out = {"got": [], "rest": text, "unknown": [], "empty": [], "twice": [], "inside": [], "unclear": False}
    heads, end, pairs = [], 0, list(PAIR.finditer(text))
    for m in pairs:
        if m.start() != end:
            break
        end = m.end()
    signs = bool(pairs) and end == len(text)
    if HEADING.search(text) or SPACED.search(text) and not (signs and all(re.fullmatch(SIGN, m[2]) for m in pairs)):
        return dict(out, unclear=True)
    for m in pairs if signs else HEAD.finditer(text):
        ranges = [[int(x) for x in re.split("[-–—]", part)] for part in re.findall(ONE, m[1])]
        if any(r[0] > r[-1] for r in ranges) or len(ranges) > 1 and all(len(r) > 1 for r in ranges):      # "1-2, 2-1, 3-3": question - option
            option = [(str(r[0]), str(r[1])) for r in ranges if len(r) > 1]
            if len(option) < len(ranges) or signs or text[m.end():].strip(" .;,\n") or m.start():
                return dict(out, unclear=True)
            return dict(out, got=[i for i in option if i[0] in known], unknown=[n for n, _ in option if n not in known], rest="")
        numbers = [(str(n), len(r) > 1) for r in ranges for n in range(r[0], r[-1] + 1)]
        if signs or any(n in known for n, _ in numbers):
            heads.append((m, numbers, [str(n) for r in ranges for n in {r[0], r[-1]} if str(n) not in known]))
    if not heads:
        return out
    before = text[:heads[0][0].start()]
    out["rest"] = before.strip(" \n,;:")
    if FIRST.search(before):
        return dict(out, unclear=True)
    single, wide = {}, {}
    for i, (m, numbers, unknown) in enumerate(heads):
        answer = m[2] if signs else "" if m["none"] is not None else text[m.end():heads[i + 1][0].start() if i + 1 < len(heads) else len(text)].strip(" \n,;")
        answer = re.sub(r"(?i)^(" + WORDS + r")\.$", r"\1", answer)
        out["unknown"] += unknown
        if answer.endswith(":"):             # a heading: "Yes:\n1\n2\nNo:\n3"
            return dict(out, unclear=True)
        out["inside"] += [n for n in INSIDE.findall(answer) if n in known and n not in [i for i, _ in numbers]]
        for n, by_range in numbers:
            if n not in known:
                continue
            if not answer:
                out["empty"].append(n)
                continue
            box = wide if by_range else single
            out["twice"] += [n] if n in box else []
            box[n] = box[n] + "\n" + answer if n in box else answer
    out["got"] = list({**wide, **single}.items())            # "5 no, 1-10 yes": the number itself is more exact than a range
    out["empty"] = [n for n in dict.fromkeys(out["empty"]) if n not in single and n not in wide]
    return out

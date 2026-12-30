"""Lexical primitives for proseview.

Pure text crunchers with no knowledge of scenes or config: word and token
regexes, the stopword/filter/sensory/lyrical/hyperbole word lists, MATTR and
MTLD computation, sentence splitting, and ``analyze_style_shape``. Everything
here takes raw strings and returns data.

Example:
    >>> tokens = lexical_tokens("The quick brown fox")
    >>> moving_average_ttr(tokens)
    1.0
"""

from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from .callouts import strip_markers


WORD_RE = re.compile(r"[A-Za-z0-9]+(?:['\u2019-][A-Za-z0-9]+)*")
LEXICAL_WORD_RE = re.compile(r"[A-Za-z]+(?:['\u2019-][A-Za-z]+)*")
FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", re.DOTALL)
ITALIC_RE = re.compile(r"(?<!\*)\*([^*\n]+)\*(?!\*)")
FIRST_PERSON_RE = re.compile(r"\b(?:i|me|my|mine|myself)\b", re.IGNORECASE)
# Irregular past participles, which do not end in -ed and so have to be listed.
_PARTICIPLES = (
    "born|bought|broken|brought|built|caught|chosen|done|drawn|driven|eaten|"
    "fallen|felt|fought|found|given|gone|grown|heard|held|hidden|hit|hurt|kept|"
    "known|laid|led|left|lost|made|meant|met|paid|put|read|ridden|rung|risen|"
    "said|seen|sold|sent|set|shaken|shot|shut|sung|sunk|spoken|spent|stood|"
    "stolen|struck|swept|swum|taken|taught|thrown|torn|told|thought|"
    "understood|woken|worn|won|written"
)

PASSIVE_VOICE_RE = re.compile(
    r"\b(am|are|is|was|were|be|been|being)\b\s+"
    r"(\w+ed|" + _PARTICIPLES + r")\b"
    r"(?P<agent>\s+by\b)?",
    re.IGNORECASE,
)

# "be + X" where X is nearly always describing a state rather than naming an
# action done to the subject: "she was tired" is not passive voice, but
# "he was surprised by the noise" is. The agent decides it, so these are
# skipped only when no "by" follows.
ADJECTIVAL_PARTICIPLES = {
    "tired", "excited", "scared", "interested", "married", "worried",
    "pleased", "annoyed", "bored", "confused", "frightened", "done",
    "finished", "gone", "closed", "prepared", "determined", "concerned",
    "satisfied", "disappointed", "embarrassed", "exhausted", "involved",
    "known", "used", "supposed", "dressed", "seated", "armed", "surprised",
    "ashamed", "amused", "delighted", "relieved", "alarmed", "puzzled",
}


def passive_spans(text: str) -> list[tuple[int, int]]:
    """Return ``(start, end)`` offsets of likely passive-voice constructions.

    The bare "be + participle" shape over-fires on predicate adjectives --
    "she was tired", "he was excited" -- which are states, not passives. A
    following "by" agent is what separates the two, so a participle on
    :data:`ADJECTIVAL_PARTICIPLES` counts only when one is present.

    The span stops at the participle so the "by" is not highlighted as part of
    the construction.
    """
    spans: list[tuple[int, int]] = []
    for match in PASSIVE_VOICE_RE.finditer(text):
        participle = match.group(2).lower()
        if participle in ADJECTIVAL_PARTICIPLES and not match.group("agent"):
            continue
        spans.append((match.start(), match.end(2)))
    return spans

MATTR_WINDOW = 100
MTLD_THRESHOLD = 0.72
SHORT_PARAGRAPH_WORDS = 40
TOP_REPETITION_TERMS = 6

COMMON_STOPWORDS = {
    "a", "about", "after", "again", "all", "almost", "also", "always", "am",
    "an", "and", "any", "are", "as", "at", "back", "be", "because", "been",
    "before", "being", "but", "by", "can", "could", "did", "do", "does",
    "don't", "down", "even", "every", "for", "from", "get", "go", "good",
    "had", "has", "have", "he", "her", "here", "him", "his", "how", "i",
    "if", "in", "into", "is", "it", "it's", "its", "just", "know", "like",
    "look", "make", "maybe", "me", "more", "most", "my", "need", "no",
    "not", "now", "of", "on", "one", "only", "or", "other", "our", "out",
    "over", "really", "right", "say", "says", "said", "see", "she", "so",
    "some", "still", "than", "that", "the", "their", "them", "then",
    "there", "these", "they", "thing", "this", "those", "through", "to",
    "too", "up", "us", "very", "want", "was", "way", "went", "we", "well",
    "were", "what", "when", "which", "who", "will", "with", "would",
    "yeah", "you", "your", "asked", "asks", "tell", "tells", "told",
    "looked", "turn", "turned",
}
#: Words too common in any English prose to say what a scene is about. Only
#: the Keywords column reads this; repetition and highlights keep their own,
#: smaller list, because "became" repeated six times is worth seeing there.
KEYWORD_STOPWORDS = frozenset({
    "above", "across", "actually", "after", "afterwards", "against", "ahead",
    "along", "already", "although", "among", "another", "anyone", "anything",
    "anyway", "anywhere", "around", "away", "became", "become", "becomes",
    "becoming", "behind", "below", "beside", "besides", "between", "beyond",
    "both", "came", "cannot", "come", "comes", "coming", "couldn", "didn",
    "done", "during", "each", "eight", "either", "eleven", "else",
    "elsewhere", "enough", "ever", "everyone", "everything", "everywhere",
    "except", "felt", "few", "fifteen", "fifty", "first", "five", "forty",
    "four", "full", "further", "gave", "getting", "give", "gives", "going",
    "gone", "goes", "got", "gotten", "half", "hardly", "having", "hence",
    "herself", "himself", "however", "hundred", "inside", "instead",
    "itself", "keep", "kept", "last", "later", "least", "less", "let",
    "lets", "little", "long", "made", "makes", "making", "many", "might",
    "mine", "minute", "minutes", "moment", "much", "must", "myself",
    "near", "nearly", "neither", "never", "next", "nine", "nobody", "none",
    "nothing", "often", "once", "ones", "onto", "others", "otherwise",
    "ours", "ourselves", "outside", "own", "part", "perhaps", "place",
    "possible", "probably", "quite", "rather", "same", "second", "seem",
    "seemed", "seems", "seen", "seven", "several", "shall", "should",
    "since", "six", "sixty", "something", "sometimes", "somewhere", "soon",
    "such", "sure", "take", "taken", "takes", "taking", "ten", "thanks",
    "themselves", "thing", "things", "think", "thirty", "though", "three",
    "thousand", "time", "times", "together", "took", "toward", "towards",
    "twelve", "twenty", "two", "under", "until", "upon", "used", "uses",
    "using", "whatever", "whenever", "where", "whether", "while", "whole",
    "whom", "whose", "why", "within", "without", "yet", "yours",
    "yourself", "yourselves",
})

FILTER_VERBS = {
    "saw", "heard", "felt", "noticed", "noticing", "smelled", "tasted",
    "thought", "thinking", "knew", "knowing", "wondered", "realized",
    "realizing", "seemed", "seeming", "looked", "looking", "watched",
    "watching",
}
CRUTCH_WORDS = {
    "just", "very", "really", "suddenly", "actually", "basically",
    "essentially", "literally", "slightly", "somewhat", "somehow", "indeed",
    "quite", "rather", "pretty",
}
SENSORY_WORDS = {
    "sight": {"red", "blue", "green", "yellow", "bright", "dark", "neon",
              "glow", "shadow", "shimmer", "pale", "vibrant", "color",
              "light", "silhouette"},
    "sound": {"whisper", "shout", "roar", "hum", "silence", "noise", "echo",
              "rattle", "thump", "rhythm", "melody", "clatter", "splash",
              "bleed"},
    "smell": {"scent", "aroma", "perfume", "smoke", "musk", "stink",
              "fragrance", "breath", "odor", "vanilla", "ash", "chlorine"},
    "touch": {"cold", "warm", "hot", "rough", "soft", "sharp", "smooth",
              "pressure", "heavy", "weight", "texture", "wet", "dry", "skin"},
    "taste": {"bitter", "sweet", "sour", "salt", "tongue", "flavor",
              "metallic", "delicious", "savory", "whiskey", "coffee",
              "saffron"},
}
LYRICAL_MARKERS = {
    "like", "as", "seemed", "became", "seeming", "transformed", "shimmered",
    "bloomed", "dissolved", "echoed",
}
HYPERBOLE_WORDS = {
    "never", "always", "forever", "perfect", "impossible", "utterly",
    "completely", "entirely", "absolute", "totally", "worst", "best",
    "everything", "nothing",
}


#: Glue words: the most common English function words, which hold a sentence
#: together but carry little of its meaning. A sentence made mostly of them
#: takes a long time to say little. Articles and determiners, pronouns,
#: prepositions, auxiliaries and modals, conjunctions, the commonest
#: contractions, and a few adverbs that work the same way ("not", "just").
#: Kept apart from the stopword lists, which answer a different question.
GLUE_WORDS = frozenset({
    # articles and determiners
    "a", "an", "the", "this", "that", "these", "those", "some", "any", "each",
    "every", "either", "neither", "no", "all", "both", "few", "many", "much",
    "more", "most", "less", "least", "other", "another", "such", "own",
    "same", "several", "enough", "one",
    # pronouns
    "i", "me", "my", "mine", "myself", "you", "your", "yours", "yourself",
    "yourselves", "he", "him", "his", "himself", "she", "her", "hers",
    "herself", "it", "its", "itself", "we", "us", "our", "ours", "ourselves",
    "they", "them", "their", "theirs", "themselves", "who", "whom", "whose",
    "which", "what", "whatever", "whoever", "someone", "something", "anyone",
    "anything", "everyone", "everything", "nobody", "nothing", "somebody",
    "anybody", "everybody",
    # prepositions
    "about", "above", "across", "after", "against", "along", "among",
    "around", "as", "at", "before", "behind", "below", "beneath", "beside",
    "between", "beyond", "by", "down", "during", "except", "for", "from",
    "in", "inside", "into", "like", "near", "of", "off", "on", "onto", "out",
    "outside", "over", "past", "since", "through", "throughout", "till",
    "to", "toward", "towards", "under", "until", "up", "upon", "with",
    "within", "without", "per",
    # auxiliaries and modals
    "am", "is", "are", "was", "were", "be", "been", "being", "have", "has",
    "had", "having", "do", "does", "did", "doing", "will", "would", "shall",
    "should", "can", "could", "may", "might", "must", "ought",
    # conjunctions and question words
    "and", "but", "or", "nor", "so", "yet", "if", "because", "although",
    "though", "while", "whereas", "unless", "whether", "than", "then",
    "once", "when", "whenever", "where", "wherever", "why", "how",
    # contractions
    "it's", "i'm", "i'd", "i'll", "i've", "you're", "you'd", "you'll",
    "he's", "he'd", "she's", "she'd", "we're", "they're", "that's",
    "there's", "let's", "don't", "didn't", "doesn't", "isn't", "wasn't",
    "weren't", "aren't", "can't", "couldn't", "won't", "wouldn't",
    "shouldn't", "hadn't", "hasn't", "haven't",
    # adverbs that work as glue
    "not", "very", "just", "also", "too", "only", "even", "still", "there",
    "here", "now", "again", "ever", "quite", "rather", "really", "perhaps",
    "maybe", "well", "back", "away", "oh",
})



def glue_share_pct(text: str) -> int:
    """The share of *text*'s words that are :data:`GLUE_WORDS`, as a whole percentage."""
    words = [w.lower().replace("\u2019", "'") for w in LEXICAL_WORD_RE.findall(text)]
    return round(sum(w in GLUE_WORDS for w in words) * 100 / len(words)) if words else 0

#: Verbs that attribute speech in a dialogue tag ("she said", "cried Alice"),
#: in the past and present tense both, since a book may use either, and in
#: the plain form a first-person present tag takes ("I say").
SPEECH_VERBS = frozenset({
    "say", "ask", "reply", "cry", "whisper", "shout", "mutter", "hiss",
    "snap", "exclaim", "answer", "call", "add", "remark", "murmur", "growl",
    "yell", "scream", "sob", "demand", "insist", "explain", "continue",
    "repeat", "agree", "admit", "protest", "whimper", "groan", "moan",
    "mumble", "stammer", "stutter", "gasp", "roar", "bark", "bellow",
    "sneer", "retort", "interrupt", "suggest", "warn", "tell", "plead", "beg",
    "said", "says", "asked", "asks", "replied", "replies", "cried", "cries",
    "whispered", "whispers", "shouted", "shouts", "muttered", "mutters",
    "hissed", "hisses", "snapped", "snaps", "exclaimed", "exclaims",
    "answered", "answers", "called", "calls", "added", "adds", "remarked",
    "remarks", "murmured", "murmurs", "growled", "growls", "yelled", "yells",
    "screamed", "screams", "sobbed", "sobs", "demanded", "demands",
    "insisted", "insists", "explained", "explains", "continued", "continues",
    "repeated", "repeats", "agreed", "agrees", "admitted", "admits",
    "protested", "protests", "whimpered", "whimpers", "groaned", "groans",
    "moaned", "moans", "mumbled", "mumbles", "stammered", "stammers",
    "stuttered", "stutters", "gasped", "gasps", "roared", "roars", "barked",
    "barks", "bellowed", "bellows", "sneered", "sneers", "retorted",
    "retorts", "interrupted", "interrupts", "suggested", "suggests",
    "warned", "warns", "told", "tells", "pleaded", "pleads", "begged", "begs",
})
#: The two tags readers stop seeing; every other speech verb is noticed.
PLAIN_SPEECH_VERBS = frozenset({"say", "said", "says", "ask", "asked", "asks"})
#: Things a face or body does, not ways of speaking: "Fine," she smiled.
NON_SPEECH_TAG_VERBS = frozenset({
    "smile", "laugh", "grin", "shrug", "nod", "sigh", "frown", "chuckle",
    "smiled", "smiles", "laughed", "laughs", "grinned", "grins", "shrugged",
    "shrugs", "nodded", "nods", "sighed", "sighs", "frowned", "frowns",
    "chuckled", "chuckles",
})

@dataclass(frozen=True)
class LexicalStats:
    tokens: int
    types: int
    ttr: float
    mattr: float
    mtld: float


def paragraph_blocks(text: str) -> list[str]:
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    return [b for b in blocks if not b.startswith("#")]


#: An HTML comment, where a writer keeps TODOs and notes (``<!-- TODO: ... -->``).
#: It never reaches past its own ``-->``, so two comments cannot swallow the
#: prose between them.
_COMMENT = r"<!--(?:(?!-->).)*-->"
_LEADING_COMMENT_RE = re.compile(r"\A[ \t]*" + _COMMENT + r"[ \t]*(?:\n\n|\n?\Z)", re.DOTALL)
_PARAGRAPH_COMMENT_RE = re.compile(r"\n\n[ \t]*" + _COMMENT + r"[ \t]*(?=\n\n|\n?\Z)", re.DOTALL)
_INLINE_COMMENT_RE = re.compile(r"[ \t]*" + _COMMENT, re.DOTALL)


def prose_only(text: str) -> str:
    """*text* without its HTML comments: the prose a reader would read.

    TODOs and notes live in comments. Counted as prose they made annotating a
    scene look like writing it, and moved every measure taken from it. A
    comment that is a paragraph of its own goes with its paragraph break, and
    one inside a paragraph with the space before it, so the prose left over
    is what it would be had the comment never been written.

    Measure this; keep the original wherever lines or offsets are needed.
    """
    text = _LEADING_COMMENT_RE.sub("", text)
    text = _PARAGRAPH_COMMENT_RE.sub("", text)
    # Remove Obsidian %%comments%% and unwrap [[links]] / ==highlights== so
    # notes to self never inflate word counts or skew Analysis.
    from .obsidian import strip_obsidian_for_prose
    text = strip_obsidian_for_prose(text)
    # A callout's ``[!type]`` marker is markup; its title and body are prose.
    return strip_markers(_INLINE_COMMENT_RE.sub("", text))


# Markup WORD_RE would read as words: footnote markers ([^1], [^1]:), task
# boxes ([x]), and emphasis marks inside a word (_Un_important is one word).
_COUNT_MARKUP_RE = re.compile(r"\[\^[^\]\s]+\]:?|^(\s*(?:[-+*]|\d+[.)])\s+)\[[ xX]\]", re.M)


def count_words(text: str) -> int:
    text = _COUNT_MARKUP_RE.sub(lambda m: m.group(1) or " ", text)
    return len(WORD_RE.findall(text.replace("*", "").replace("_", "")))


def lexical_tokens(text: str) -> list[str]:
    return [m.group(0).lower() for m in LEXICAL_WORD_RE.finditer(text)]


def type_token_ratio(tokens: list[str]) -> float:
    return len(set(tokens)) / len(tokens) if tokens else 0.0


def moving_average_ttr(tokens: list[str], window: int = MATTR_WINDOW) -> float:
    if not tokens:
        return 0.0
    if len(tokens) <= window:
        return type_token_ratio(tokens)
    total = sum(len(set(tokens[s:s + window])) / window for s in range(len(tokens) - window + 1))
    return total / (len(tokens) - window + 1)


def mtld(tokens: list[str], threshold: float = MTLD_THRESHOLD) -> float:
    if not tokens:
        return 0.0

    def count_factors(seq: list[str]) -> float:
        factors, types, start = 0.0, set(), 0
        for idx, tok in enumerate(seq, 1):
            types.add(tok)
            if len(types) / (idx - start) <= threshold:
                factors += 1.0
                types.clear()
                start = idx
        rem = len(seq) - start
        if rem and len(types) / rem != 1.0:
            factors += (1.0 - (len(types) / rem)) / (1.0 - threshold)
        return factors

    f, r = count_factors(tokens), count_factors(list(reversed(tokens)))
    return (len(tokens) / f + len(tokens) / r) / 2.0 if f and r else 0.0


def calculate_lexical_stats(text: str) -> LexicalStats:
    toks = lexical_tokens(text)
    return LexicalStats(len(toks), len(set(toks)), type_token_ratio(toks),
                        moving_average_ttr(toks), mtld(toks))


# A candidate sentence end: . ! ? or an ellipsis, with any closing quote or
# bracket, then the space before the next sentence.
_SENTENCE_END_RE = re.compile(r"([.!?\u2026]+)[\"'\u201d\u2019)\]]*(\s+)")
#: Words a full stop follows without ending the sentence ("Mr. Smith").
ABBREVIATIONS = frozenset({
    "mr", "mrs", "ms", "dr", "st", "jr", "sr", "prof", "vs", "etc", "e.g", "i.e",
})
_WORD_BEFORE_RE = re.compile(r"([A-Za-z]+(?:\.[A-Za-z]+)*)\Z")


def _ends_sentence(text: str, match: re.Match[str]) -> bool:
    # A lowercase word after the stop carries the sentence on: '"Wait!" she
    # said.', 'and then... nothing'.
    if text[match.end():match.end() + 1].islower():
        return False
    if match.group(1) == ".":
        before = _WORD_BEFORE_RE.search(text[max(0, match.start() - 12):match.start()])
        if before:
            word = before.group(1)
            # A capital on its own is an initial ("J. R. Tolkien"), except "I".
            if word.lower() in ABBREVIATIONS or (len(word) == 1 and word.isupper() and word != "I"):
                return False
    return True


def sentence_spans(text: str) -> list[tuple[int, int]]:
    """``(start, end)`` offsets of each sentence in *text*, closing marks included.

    The one splitter every sentence measure uses, so the average sentence
    length and the highlight passes agree on where a sentence ends.
    """
    spans: list[tuple[int, int]] = []
    start = 0
    for match in _SENTENCE_END_RE.finditer(text):
        if _ends_sentence(text, match):
            spans.append((start, match.start(2)))
            start = match.end()
    spans.append((start, len(text.rstrip())))
    out = []
    for a, b in spans:
        a += len(text[a:b]) - len(text[a:b].lstrip())
        if a < b:
            out.append((a, b))
    return out


def split_sentences(text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", text.strip())
    return [flat[a:b] for a, b in sentence_spans(flat) if count_words(flat[a:b]) > 0]


# Opening and closing marks of speech. A curly single quote opens only after a
# space or a dash, and closes only before a non-letter, so "don’t" stays prose;
# a ‘ that starts an elision ("‘em", "‘til") opens nothing.
_DIALOGUE_RE = re.compile(
    r'"[^"]*(?:"|$)|\u201c[^\u201d]*(?:\u201d|$)'
    r"|(?:(?<=^)|(?<=[\s\u2014(]))\u2018(?!(?:em|tis|twas|til|cause|n)\b)"
    r".*?(?:\u2019(?![A-Za-z])|$)",
    re.DOTALL,
)


def dialogue_spans(paragraph: str) -> list[tuple[int, int]]:
    """Character spans of ``paragraph`` that are speech, quotes included.

    Speech running on into the next paragraph has no closing mark, as is the
    convention, so an unclosed quote runs to the end of its paragraph.
    """
    return [m.span() for m in _DIALOGUE_RE.finditer(paragraph)]


def text_dialogue_spans(text: str) -> list[tuple[int, int]]:
    """:func:`dialogue_spans` over a whole scene, as offsets into *text*.

    Read paragraph by paragraph, so a quote left open at a paragraph's end
    (speech running on) never pairs with the next paragraph's opening mark.
    """
    spans: list[tuple[int, int]] = []
    start = 0
    for gap in re.finditer(r"\n\s*\n|\Z", text):
        spans.extend((start + a, start + b) for a, b in dialogue_spans(text[start:gap.start()]))
        start = gap.end()
        if gap.start() == len(text):
            break
    return spans


def dialogue_text(text: str) -> list[str]:
    """The speech in *text*, one string per quote, read paragraph by paragraph."""
    return [text[a:b] for a, b in text_dialogue_spans(text)]


def build_content_stopwords(root: Path, characters_dir: str = "story-bible/characters") -> set[str]:
    sw = set(COMMON_STOPWORDS)
    char_dir = root / characters_dir
    if char_dir.exists():
        for p in char_dir.glob("*.md"):
            for t in lexical_tokens(p.stem.replace("-", " ")):
                sw.add(t)
    return sw


_STEM_SUFFIXES: tuple[str, ...] = (
    "izations", "ization",
    "ations", "ation",
    "ating", "ated", "ates",
    "tions", "tion",
    "nesses", "ness",
    "ments", "ment",
    "izing", "ized", "izes", "ize",
    "ising", "ised", "ises", "ise",
    "ings", "ing",
    "ities", "ity",
    "ally", "edly", "fully", "ably", "ibly",
    "ible", "able",
    "less",
    "ate",
    "ers", "er",
    "ied", "ies",
    "ed", "ly", "al",
    "es", "s",
)
_STEM_MIN_LEN = 3


def _stem(word: str) -> str:
    w = word.lower()
    for suffix in _STEM_SUFFIXES:
        if w.endswith(suffix) and len(w) - len(suffix) >= _STEM_MIN_LEN:
            stem = w[: -len(suffix)]
            if suffix in ("ied", "ies"):
                stem += "y"
            return stem
    return w


def top_repeated_content_words(text: str, sw: set[str],
                               limit: int = TOP_REPETITION_TERMS) -> tuple[float, tuple[str, ...]]:
    toks = [t for t in lexical_tokens(text) if t not in sw and len(t) >= 3 and "'" not in t]
    if not toks:
        return 0.0, ()

    stem_groups: dict[str, Counter[str]] = defaultdict(Counter)
    for tok in toks:
        stem_groups[_stem(tok)][tok] += 1

    rep = [
        (sum(c.values()), c)
        for c in stem_groups.values()
        if sum(c.values()) >= 3
    ]
    if not rep:
        return 0.0, ()

    rep.sort(key=lambda x: x[0], reverse=True)
    score = rep[0][0] * 1000 / len(toks)

    examples: list[str] = []
    for total, word_counts in rep[:limit]:
        all_forms = [w for w, _ in word_counts.most_common()]
        label = "/".join(all_forms)
        examples.append(f"{label}\u00a0\u00d7{total}")

    return score, tuple(examples)


def analyze_style_shape(text: str, sw: set[str]) -> dict[str, object]:
    words = count_words(text)
    paras = paragraph_blocks(text)
    para_counts = [count_words(b) for b in paras]
    sents = split_sentences(text)
    sent_counts = [count_words(s) for s in sents]
    dlg_quotes = dialogue_text(text)
    dlg_words = sum(count_words(q) for q in dlg_quotes)
    score, ex = top_repeated_content_words(text, sw)

    first_person = len(FIRST_PERSON_RE.findall(text))
    italics = len(ITALIC_RE.findall(text))
    questions = text.count("?")
    filter_count = sum(len(re.findall(rf"\b{v}\b", text, re.IGNORECASE)) for v in FILTER_VERBS)
    passive_count = len(passive_spans(text))
    crutch_count = sum(len(re.findall(rf"\b{v}\b", text, re.IGNORECASE)) for v in CRUTCH_WORDS)

    sensory_count = 0
    for cat in SENSORY_WORDS.values():
        sensory_count += sum(len(re.findall(rf"\b{v}\b", text, re.IGNORECASE)) for v in cat)

    avg_sent = sum(sent_counts) / len(sent_counts) if sent_counts else 0.0
    # An empty, whitespace-only, or frontmatter-only scene has no words. Without
    # this guard one blank file takes down the whole dashboard build, not just
    # its own row.
    dialogue_share = (dlg_words / words) if words else 0.0
    energy = 10.0 + (dialogue_share * 5.0) - (avg_sent / 2.0)

    dlg_text = " ".join(dlg_quotes)
    dlg_toks = [t for t in lexical_tokens(dlg_text) if t not in sw and len(t) > 3]
    top_dlg = tuple(w for w, _ in Counter(dlg_toks).most_common(5))

    return {
        "avg_sentence_words": avg_sent,
        "sent_len_stdev": statistics.stdev(sent_counts) if len(sent_counts) > 1 else 0.0,
        "dialogue_pct": (dlg_words / words * 100) if words else 0.0,
        "short_paragraph_pct": (sum(1 for c in para_counts if c <= SHORT_PARAGRAPH_WORDS)
                                / len(para_counts) * 100) if para_counts else 0.0,
        "avg_paragraph_words": sum(para_counts) / len(para_counts) if para_counts else 0.0,
        "first_person_per_1k": first_person * 1000 / words if words else 0.0,
        "italics_per_1k": italics * 1000 / words if words else 0.0,
        "questions_per_1k": questions * 1000 / words if words else 0.0,
        "filter_verbs_per_1k": filter_count * 1000 / words if words else 0.0,
        "passive_per_1k": passive_count * 1000 / words if words else 0.0,
        "crutch_per_1k": crutch_count * 1000 / words if words else 0.0,
        "sensory_density": sensory_count * 1000 / words if words else 0.0,
        "energy_score": energy,
        "top_dialogue": top_dlg,
        "repetition_score": score,
        "repetition_examples": ex,
    }

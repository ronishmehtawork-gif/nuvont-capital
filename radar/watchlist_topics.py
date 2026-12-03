"""Which exchange filings, headlines and block deals matter to the research desk, and which are routine.

One set of rules, written once. The page builder (watchlist_site.py) copies it into the page's own configuration, so the Python
side and the browser side cannot drift apart; tests/test_watchlist_topics.py runs the same cases through both.

How it decides, in plain words
  * An NSE filing carries NSE's own category label ("Bagging/Receiving of orders/contracts", "Credit Rating", ...). The label decides
    first. Where the label is generic ("Press Release", "General Updates", "Updates", "Others", or no label at all) or says nothing
    about the content ("Outcome of Board Meeting", "Resignation"), a few words in the title decide instead.
  * The first rule that matches wins, in the order below. A filing that matches no rule is Routine.
  * Important = Results, Orders and capex, Concall and presentation, Governance and legal, Corporate action, Credit rating,
    Exchange clarification, and Block deal (a deal in the last 7 days). Everything else is still shown, under "All".
  * A headline is Important only when its own words match one of those topics.

Neutral by design: a topic names what a filing is about. It never says whether the news is good or bad, and nothing here is advice.

Both engines read the same patterns: keep them to what Python's `re` and JavaScript's RegExp share (\\b, \\W, (?:...), |, ?, *, +, {m,n},
[...], ^, $) and always case-insensitive. Text is lower-cased and its white space collapsed before any rule sees it.
"""
from __future__ import annotations

import re

# id, name shown on the page, is it Important
TOPICS = (
    ("results", "Results", True),
    ("orders", "Orders and capex", True),
    ("concall", "Concall and presentation", True),
    ("governance", "Governance and legal", True),
    ("action", "Corporate action", True),
    ("rating", "Credit rating", True),
    ("clarify", "Exchange clarification", True),
    ("block", "Block deal", True),
    ("news", "News", False),
    ("routine", "Routine", False),
)
LABELS = {t: name for t, name, _ in TOPICS}
IMPORTANT = frozenset(t for t, _, imp in TOPICS if imp)
BLOCK_DAYS = 7          # a block deal this recent is Important
MAX_TEXT = 700          # characters of title and detail the rules read

# The label a filing carries when it names no subject, or none at all (filings that came from Screener have no label). "Company Update" and
# "Board Meeting" are the exchange's own catch-all labels.
GENERIC = r"^(?:press release|general updates?|updates?|others?|company update|board meeting)?$"

RESULT_WORDS = (r"financial results?|\bunaudited\b|\baudited\b|\bresults? for\b|\bquarter(?:ly)? (?:ended|results?)|"
                r"\bhalf[- ]?year(?:ly)? (?:ended|results?)|\byear ended|\bq[1-4] (?:fy|results?)")
CONCALL_WORDS = r"\btranscripts?\b|\baudio\b|\brecordings?\b|\bvideo\b|\bpresentations?\b"
LEADERSHIP_WORDS = (r"\b(?:managing director|md|ceo|cfo|chairman|chairperson|chief executive|chief financial|"
                    r"whole[- ]?time director|wtd|key managerial|kmp)\b")
PENALTY_WORDS = (r"\bpenalt(?:y|ies)\b|show[- ]?cause|\bsebi\b.{0,40}\border\b|\border\b.{0,40}\bsebi\b|\bgst\b|income[- ]tax|"
                 r"\btax (?:demand|notice|order|authorit)")
ORDER_WORDS = r"\borders?\b|\bawarded?\b|\bawards?\b|letter of (?:award|intent)|\bloi\b|\bcapex\b|capital expenditure"
FUNDRAISE_WORDS = r"dividend|fund[- ]?rais|\bissue\b|\bncds?\b|buy[- ]?back|acquisition|merger|scheme"
ALLOTMENT_WORDS = r"preferential|\brights\b|\bqip\b|warrants?|convertible|debentures?"

# (topic, category pattern, wording pattern). Either may be "": both given means both must match. First match wins.
# "Confirmed" labels were seen on the live database in the 3 Dec 2026 read-only check; the others are NSE's label families.
ANNOUNCEMENT_RULES = (
    # Results: Integrated Filing- Financial; Clarification - Financial Results; Reply to Clarification- Financial results;
    # Reasons for Delayed/Non-submission of Financial Results; Voluntary Revision of Financial statements or Report
    ("results", r"integrated filing\W*financial|clarification\W*financial results?|reasons for delayed|voluntary revision of financial|^results?$", ""),
    ("results", r"^outcome of board meeting", RESULT_WORDS),
    ("results", GENERIC, RESULT_WORDS),
    # Concall and presentation: Investor Presentation; Analysts/Institutional Investor Meet/Con. Call Updates only when the notice is a
    # transcript, a recording or a presentation (a schedule or an intimation stays Routine)
    ("concall", r"^investor presentation", ""),
    ("concall", r"investor meet|con\. ?call", CONCALL_WORDS),
    # Governance and legal
    ("governance", (r"resignation of (?:director|kmp|statutory|auditor)|change in auditors?|\bauditors?\b|\bfraud|\bdefault|forensic|litigation|"
                    r"dispute|action\(s\)|actions? initiated|orders? passed|insolvency|bankrupt|\barrest|"
                    r"material (?:event|issue|information|development)|suspension of trading|\bstrikes?\b|lock-?outs?|disturbance|"
                    r"disruption|closure of (?:operations?|units?|plants?|facilit|division|business)"), ""),
    ("governance", r"^(?:appointment|change in management|change in directors?|cessation|retirement|resignation)\b", LEADERSHIP_WORDS),
    ("governance", GENERIC, PENALTY_WORDS),
    # Corporate action
    ("action", (r"^(?:dividend|bonus|sub-?division|stock split|buy[- ]?back|rights\b|preferential|qip|qualified institutional|"
                r"issue of securities|acquisition|amalgamation|merger|scheme|demerger|sale or disposal|disposal|diversification|"
                r"restructuring|open offer|delisting|change (?:in|of) name|name change|alteration of capital|authori[sz]ed capital|"
                r"conversion|redemption|record date|corporate actions?$)"), ""),
    ("action", r"^allotment of securities", ALLOTMENT_WORDS),
    ("action", r"^outcome of board meeting", FUNDRAISE_WORDS),
    # Orders and capex: Bagging/Receiving of orders/contracts; Awarding of order(s)/contract(s); capacity and production notices; tie-ups
    ("orders", (r"bagging|receiving of orders|awarding of order|capacity addition|commencement of commercial|postponement of commercial|"
                r"commercial production|strategic tie|\bmou\b|^agreements?\b"), ""),
    ("orders", GENERIC, ORDER_WORDS),
    # Credit rating (the Credit Rating labels) and Exchange clarification (Price movement, Spurt in Volume, News Verification, Rumour Verification)
    ("rating", r"credit rating", ""),
    ("clarify", r"price movement|spurt in volume|(?:news|rumou?r) verification|regulation 30\(11\)", ""),
)

# Market chatter about derivatives ("call contracts", "put contracts", "futures contracts", strike price, open interest, option chain, F&O)
# uses the word "contract" for a traded instrument, not for work a company has won. It is kept apart from Orders and capex.
DERIVATIVES_WORDS = (r"\b(?:call|put|futures?|options?|index|weekly|monthly|derivatives?) contracts?\b|\bf ?& ?o\b|\bf and o\b|\bfno\b|"
                     r"\bstrike prices?\b|\bopen interest\b|\boption chain\b|\bfutures? (?:and|&) options?\b|\bderivatives?\b|"
                     r"\boptions? (?:expiry|writers?|trad(?:e|ing)|premium)\b|\bnifty (?:futures|options)\b")
# Wording that can only mean work, an order book or a project: it counts even when a headline also mentions derivatives.
STRONG_ORDER_WORDS = (r"work orders?|purchase orders?|\bepc\b|letter of (?:award|intent)|\bloi\b|\bawarded\b|\border (?:book|inflow|win)s?\b|"
                      r"\borders? (?:worth|valued|of (?:rs|inr)\b)|\b(?:bags?|bagged|wins?|won|secures?|secured|receives?|received)\b.{0,40}\borders?\b|"
                      r"\b(?:epc|construction|supply|service|infrastructure|government|defence|road|rail|metro|power|project|turnkey|maintenance) contracts?\b|"
                      r"\bcapex\b|capital expenditure")

# A headline has no category, so only its own words count. A call or presentation is checked before results, so "earnings call" is a
# concall headline, not a results one. Not tuned on live headlines yet (the
# database held 62 when this was written): see the build notes in claude/watchlist-desk-spec.md.
HEADLINE_RULES = (
    ("concall", r"earnings call|\bconcall\b|conference call|investor presentation|transcript"),
    ("results", r"\bresults?\b|\bq[1-4]\b|\bquarter(?:ly)?\b|\bnet profit\b|\bearnings\b"),
    ("governance", (r"\bfraud\b|\bdefaults?\b|\bdefaulted\b|\binsolvency\b|\bnclt\b|\bsebi\b|\bpenalt(?:y|ies)\b|show[- ]?cause|"
                    r"\binvestigation\b|\bprobe\b|\braid\b|\barrest|\bresign|\bceo\b|\bcfo\b|managing director|\bchairman\b|\bauditors?\b|\bforensic\b")),
    ("action", (r"\bdividend\b|\bbonus\b|\bsplit\b|buy[- ]?back|rights issue|\bpreferential\b|\bqip\b|fund[- ]?rais|\bmerger\b|amalgamation|"
                r"\bacquires?\b|\bacquisition\b|\bdemerger\b|open offer|\bdelist|stake (?:sale|purchase)")),
    ("orders", STRONG_ORDER_WORDS),
    ("news", DERIVATIVES_WORDS),     # derivatives chatter is never an order: it stays an ordinary headline (shown under All)
    ("orders", r"\borders?\b|\bcontracts?\b|\bbags\b|\bwins\b|\bsecures\b|awarded|letter of (?:award|intent)|capex|capital expenditure|capacity|\bcommissioned\b"),
    ("rating", r"credit rating|\brating (?:upgrade|downgrade|action|reaffirm)|(?:upgrades?|downgrades?|reaffirms?) .{0,30}rating|\b(?:crisil|icra|care ratings|india ratings)\b"),
)

_ANN = tuple((t, re.compile(c, re.I) if c else None, re.compile(x, re.I) if x else None) for t, c, x in ANNOUNCEMENT_RULES)
_NEWS = tuple((t, re.compile(x, re.I)) for t, x in HEADLINE_RULES)


def norm(value) -> str:
    """Lower case, one space between words: what every rule reads. (The page does the same with toLowerCase and \\s+.)"""
    return " ".join(str(value if value is not None else "").lower().split())


def topic_for_announcement(category, title, detail="") -> str:
    """The topic of one exchange filing: a topic id from TOPICS ("routine" when no rule matches)."""
    cat = norm(category)
    text = norm((str(title or "") + " " + str(detail or ""))[:MAX_TEXT])
    for topic, cat_re, txt_re in _ANN:
        if cat_re is not None and not cat_re.search(cat):
            continue
        if txt_re is not None and not txt_re.search(text):
            continue
        return topic
    return "routine"


def topic_for_headline(title, snippet="") -> str:
    """The topic of one news headline: a topic id, or "news" when its words match none of the Important topics."""
    text = norm((str(title or "") + " " + str(snippet or ""))[:MAX_TEXT])
    for topic, txt_re in _NEWS:
        if txt_re.search(text):
            return topic
    return "news"


def is_important(topic: str) -> bool:
    return topic in IMPORTANT


def page_config() -> dict:
    """The rules as plain data for the page (JSON-safe). The page compiles each pattern once, case-insensitively."""
    return {
        "topics": [[t, name, imp] for t, name, imp in TOPICS],
        "ann": [[t, c, x] for t, c, x in ANNOUNCEMENT_RULES],
        "news": [[t, x] for t, x in HEADLINE_RULES],
        "max": MAX_TEXT,
        "blockDays": BLOCK_DAYS,
    }

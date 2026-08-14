"""Pre-compiled regex patterns for fast-path routing and chitchat shortcuts.

Moved from anora.py to reduce main-file size.  These are pure data — no
runtime dependencies on anora globals.
"""

import re

# ---------------------------------------------------------------------------
# Intent routing constants (canonical values used by LLM classifier)
# ---------------------------------------------------------------------------
ROUTING_INTENT_COMMAND = "command"
ROUTING_INTENT_QUESTION = "question"
ROUTING_INTENT_LEARNING = "learning"
ROUTING_INTENT_CHITCHAT = "chitchat"

# ---------------------------------------------------------------------------
# Deterministic command routing
# ---------------------------------------------------------------------------
RE_OPEN_YOUTUBE = re.compile(r"\bopen\s+(you\s*tube|youtube)\b", re.I)
RE_OPEN_PHOTOS = re.compile(r"\bopen\s+(my\s+)?(photo|photos|picture|pictures|gallery)\b", re.I)

RE_QUERY_DATE = re.compile(
    r"\b(what date is it|what is the date|whats the date|whats date is it|tell me the date|what day is it|today's date|todays date|current date|date today|welke datum is het|welke dag is het|quelle date sommes nous)\b",
    re.I,
)
RE_QUERY_TIME = re.compile(
    r"\b(what time is it|what is the time|what's the time|whats the time|current time|tell me the time|hoe laat is het|quelle heure est il)\b",
    re.I,
)
RE_QUERY_MY_NAME = re.compile(
    r"\b(what is my name|whats my name|do you remember my name|remember my name)\b(?!\s+is\b)",
    re.I,
)
RE_QUERY_YOUR_NAME = re.compile(
    r"\b(what is your name|whats your name|who are you|your name is|are you (anora|a bot|an ai|a computer|a program|a machine|a robot|an assistant))\b",
    re.I,
)
RE_QUERY_BIRTHDAY = re.compile(
    r"\b(when were you born|when are you born|when you are born|what is your birthday|whats your birthday|your birthday)\b",
    re.I,
)
RE_QUERY_INTERNET = re.compile(
    r"\b(do you have internet access|you have internet access|are you online|can you access the internet|do you have internet)\b",
    re.I,
)
RE_APPROVE_LOCATION = re.compile(
    r"\b(approve|aprove|allow|enable|on|yes)\b.*\b(location|location\s+access|my\s+location|use\s+my\s+location)\b",
    re.I,
)
RE_QUERY_WHERE = re.compile(
    r"\b(where\s*am\s*i|where\s*i\s*am|where\s*iam|whereami|my\s+location|current\s+location|find\s+my\s+location|find\s+my\s+address|what\s+is\s+my\s+address|locate\s+me)\b",
    re.I,
)

# ---------------------------------------------------------------------------
# Fast chitchat patterns (match at start of normalized text)
# ---------------------------------------------------------------------------
FAST_CHITCHAT = [
    (re.compile(r"^(hi|hey|hello|hallo|hoi|yo|bonjour|salut|goeiedag|goeiemorgen|goeienavond|goedemiddag|good morning|good afternoon|good evening|good night)(?![\s,;!.]*(?:my name|i'?m\b|i am\b|im\b|call me\b))([!. ].*)?$", re.I),
     ["Hello!", "Hi there!", "Hey!"]),
    (re.compile(r"^(how are you|how do you do|how is it going|how's it going|hoe gaat het|ca va|comment ca va|comment allez vous|alles goed)([? !.].*)?$", re.I),
     ["I'm doing well, thanks for asking! How can I help you?", "All good here! What can I do for you?", "Great, thanks! What's on your mind?"]),
    (re.compile(r"^(thanks|thank you|thank you so much|thx|merci|merci beaucoup|bedankt|dank je|dank u|dankjewel|dankuwel)([!. ].*)?$", re.I),
     ["You're welcome!", "Happy to help!", "Anytime!"]),
    (re.compile(r"^(bye|goodbye|see you|see ya|later|tot ziens|tot later|au revoir|a bientot|doei|dag|ciao)([!. ].*)?$", re.I),
     ["Goodbye!", "See you later!", "Take care!"]),
    (re.compile(r"^(ok|okay|sure|yes|yeah|yep|no|nope|nah|ja|nee|oui|non|alright|fine|got it|understood)(?:[!?.]+)?$", re.I),
     ["Alright! Let me know if you need anything.", "Got it. I'm here if you need me.", "Okay! Just say the word."]),
]

# ---------------------------------------------------------------------------
# Self-introduction detection (routes to fact-learning)
# ---------------------------------------------------------------------------
RE_SELF_INTRO = re.compile(
    r"\b(?:my name is)\s+[A-Za-z]"
    r"|\bi(?:'?m| am)\s+(?!from\b|in\b|at\b|located\b|living\b|a\b|an\b|the\b"
    r"|bored\b|happy\b|sad\b|tired\b|hungry\b|thirsty\b|sick\b|fine\b|good\b|ok\b|okay\b|sorry\b|sure\b|ready\b|busy\b|done\b|back\b|here\b|home\b|late\b|lost\b|stuck\b|confused\b|interested\b|not\b)[A-Za-z][A-Za-z'\- ]*$"
    r"|\bcall me\s+[A-Za-z]",
    re.I,
)

CHITCHAT_SHORTCUT = re.compile(
    r"^(what'?s up|sup|how do you feel|do you like|are you happy|are you sad|"
    r"tell me something|talk to me|i'?m bored|i'?m happy|i'?m sad|i'?m tired|"
    r"i love you|you'?re? (great|awesome|cool|nice|the best|smart)|"
    r"who made you|who created you|are you real|are you alive|"
    r"good job|well done|nice one|lol|haha|wow|cool|awesome|great)",
    re.I,
)

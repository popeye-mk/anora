"""Entertainment skills: joke, quote, story, dice, flip."""

import random
import re


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


# ---------------------------------------------------------------------------
# Static data
# ---------------------------------------------------------------------------

JOKES = [
    "Why don't programmers like nature? It has too many bugs.",
    "I told my computer I needed a break... it said: 'No problem, I'll go to sleep.'",
    "Why did the developer go broke? Because they used up all their cache.",
    "How many programmers does it take to change a light bulb? None, it's a hardware problem.",
    "I would tell you a UDP joke, but you might not get it.",
]

JOKES_NL = [
    "Waarom houden programmeurs niet van natuur? Er zitten te veel bugs in.",
    "Ik zei tegen mijn computer dat ik een pauze nodig had... hij zei: 'Geen probleem, ik ga even slapen.'",
    "Waarom ging de ontwikkelaar failliet? Omdat hij al zijn cache had opgebruikt.",
    "Hoeveel programmeurs zijn er nodig om een gloeilamp te vervangen? Geen, het is een hardwareprobleem.",
    "Ik zou je een UDP-grap vertellen, maar misschien kom je die niet.",
]

JOKES_FR = [
    "Pourquoi les programmeurs n'aiment pas la nature ? Il y a trop de bugs.",
    "J'ai dit a mon ordinateur que j'avais besoin d'une pause... il a repondu : 'Pas de probleme, je vais dormir.'",
    "Pourquoi le developpeur a-t-il fait faillite ? Parce qu'il avait utilise tout son cache.",
    "Combien de programmeurs faut-il pour changer une ampoule ? Aucun, c'est un probleme materiel.",
    "Je vous raconterais bien une blague UDP, mais vous ne la comprendrez peut-etre pas.",
]

STORIES = [
    (
        "A young fox found a lantern in the woods and carried it home each night. "
        "Soon other animals followed the light, and the dark path became a safe road for everyone. "
        "Small kindness can light a big world."
    ),
    (
        "A boy planted one seed in a cracked cup on his window. "
        "He watered it every day, even when nothing changed. "
        "On the first day of spring, a tiny green leaf appeared and taught him that patience is also progress."
    ),
    (
        "An old clock in a quiet shop had stopped for years. "
        "A child wound it gently and listened as it ticked again. "
        "The shopkeeper smiled and said, 'Time starts moving when someone believes it can.'"
    ),
]

STORIES_NL = [
    (
        "Een jong vosje vond een lantaarn in het bos en droeg hem elke avond naar huis. "
        "Al snel volgden andere dieren het licht en werd het donkere pad een veilige weg voor iedereen. "
        "Kleine vriendelijkheid kan een grote wereld verlichten."
    ),
    (
        "Een jongen plantte een zaadje in een gebarsten kopje op zijn vensterbank. "
        "Hij gaf het elke dag water, ook als er niets veranderde. "
        "Op de eerste dag van de lente verscheen een klein groen blaadje en leerde hem dat geduld ook vooruitgang is."
    ),
    (
        "Een oude klok in een stille winkel was al jaren gestopt. "
        "Een kind draaide hem voorzichtig op en luisterde hoe hij weer tikte. "
        "De winkelier glimlachte en zei: 'De tijd begint weer te lopen als iemand erin gelooft.'"
    ),
]

STORIES_FR = [
    (
        "Un petit renard trouva une lanterne dans les bois et la porta chez lui chaque soir. "
        "Bientot, d'autres animaux suivirent la lumiere et le sentier sombre devint un chemin sur pour tous. "
        "Une petite gentillesse peut illuminer un grand monde."
    ),
    (
        "Un garcon planta une graine dans une tasse felee sur sa fenetre. "
        "Il l'arrosa chaque jour, meme quand rien ne changeait. "
        "Au premier jour du printemps, une petite feuille verte apparut et lui apprit que la patience est aussi un progres."
    ),
    (
        "Une vieille horloge dans une boutique tranquille etait arretee depuis des annees. "
        "Un enfant la remonta doucement et ecouta son tic-tac reprendre. "
        "Le boutiquier sourit et dit : 'Le temps recommence quand quelqu'un y croit.'"
    ),
]


# ---------------------------------------------------------------------------
# Skill implementations
# ---------------------------------------------------------------------------

def skill_joke(args, speaker):
    rt = _rt()
    del args, speaker
    if rt.CFG.get("online_jokes_enabled", True):
        try:
            resp = rt.request_with_retry(
                "https://official-joke-api.appspot.com/random_joke",
                max_retries=1,
                timeout=5,
            )
            if resp:
                data = resp.json()
                setup = str(data.get("setup", "")).strip()
                punchline = str(data.get("punchline", "")).strip()
                if setup and punchline:
                    return rt.CommandResult(True, f"{setup} {punchline}")
        except Exception:
            pass
    lang = rt.CFG.get("speech_language", "english")
    if lang == "dutch":
        jokes = JOKES_NL
    elif lang == "french":
        jokes = JOKES_FR
    else:
        jokes = JOKES
    return rt.CommandResult(True, random.choice(jokes))


def skill_quote(args, speaker):
    rt = _rt()
    del args, speaker
    try:
        resp = rt.request_with_retry("https://zenquotes.io/api/random", max_retries=1, timeout=5)
        if resp:
            data = resp.json()
            q = data[0].get("q", "")
            a = data[0].get("a", "")
            return rt.CommandResult(True, f'"{q}" — {a}')
    except Exception:
        pass
    fallback = [
        "The only way to do great work is to love what you do. — Steve Jobs",
        "In the middle of difficulty lies opportunity. — Albert Einstein",
        "It always seems impossible until it's done. — Nelson Mandela",
    ]
    return rt.CommandResult(True, random.choice(fallback))


def skill_story(args, speaker):
    """Generate a unique children's story via LLM, falling back to static list."""
    rt = _rt()
    lang = rt.CFG.get("speech_language", "english")
    resp_lang = rt.current_response_language()
    if "dutch" in resp_lang or "nl" in resp_lang:
        lang = "dutch"
    elif "french" in resp_lang or "fr" in resp_lang:
        lang = "french"

    detail = (args or "").strip()
    lang_instruction = {"dutch": " Answer in Dutch.", "french": " Answer in French."}.get(lang, "")
    story_prompt = f"Tell a short, original children's story (4-8 sentences).{lang_instruction}"
    if detail and detail.lower() not in ("please", "story", "a story", "verhaal", "histoire"):
        story_prompt += f" Theme or request: {detail}"
    story_prompt += " Be creative and use a different setting and characters each time."
    try:
        llm_story = rt.try_local_llm(story_prompt, response_language=resp_lang, llm_sub_intent="chitchat")
        if llm_story and len(llm_story) > 30:
            return rt.CommandResult(True, llm_story)
    except Exception:
        pass
    if lang == "dutch":
        stories = STORIES_NL
    elif lang == "french":
        stories = STORIES_FR
    else:
        stories = STORIES
    return rt.CommandResult(True, random.choice(stories))


def skill_dice(args, speaker):
    rt = _rt()
    del speaker
    expr = (args or "1d6").strip().lower()
    match = re.match(r'^(\d*)d(\d+)$', expr)
    if not match:
        return rt.CommandResult(False, "Use: dice d6 / dice 2d6 / dice d20")
    count = int(match.group(1)) if match.group(1) else 1
    sides = int(match.group(2))
    if count < 1 or count > 100 or sides < 2 or sides > 10000:
        return rt.CommandResult(False, "Dice: 1-100 dice, 2-10000 sides.")
    rolls = [random.randint(1, sides) for _ in range(count)]
    total = sum(rolls)
    if count == 1:
        return rt.CommandResult(True, f"Rolled d{sides}: {total}")
    return rt.CommandResult(True, f"Rolled {count}d{sides}: {rolls} → Total: {total}")


def skill_flip(args, speaker):
    rt = _rt()
    del args, speaker
    return rt.CommandResult(True, f"Coin flip: {random.choice(['Heads', 'Tails'])}")


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

SKILLS = [
    {
        "name": "joke",
        "fn": skill_joke,
        "aliases": [
            "tell me a joke", "tell a joke", "make me laugh", "funny",
            "humor", "tell joke", "say something funny", "i want a joke",
            "tell me something funny", "tell something funny", "something funny",
            "do you know a joke", "got a joke", "any jokes",
            "can you tell a joke", "give me a joke", "say a joke",
            # Dutch
            "grap", "vertel een grap", "mop", "vertel een mop", "maak me aan het lachen",
            "iets grappigs", "zeg iets grappigs", "ken je een grap", "heb je een grap",
            # French
            "blague", "raconte une blague", "fais moi rire", "quelque chose de drole",
            "dis quelque chose de drole", "une blague", "tu connais une blague",
        ],
    },
    {
        "name": "quote",
        "fn": skill_quote,
        "aliases": [
            "inspire me", "motivate me", "give me a quote", "motivational",
            "inspiration", "say something inspiring", "daily quote",
            # Dutch
            "citaat", "inspireer me", "motiveer me", "geef me een citaat",
            "zeg iets inspirerends",
            # French
            "citation", "inspire moi", "motive moi", "donne moi une citation",
            "dis quelque chose d'inspirant",
        ],
    },
    {
        "name": "story",
        "fn": skill_story,
        "aliases": [
            "story", "tell us a story", "tell me a story", "story time", "bedtime story",
            "say a story", "short story", "another story", "one more story",
            "tell another story", "tell a story", "children story", "kids story",
            "childrens story", "a story", "can you tell a story",
            "i want a story", "i want to hear a story", "read me a story",
            # Dutch
            "verhaal", "vertel een verhaal", "verhaaltje", "slaapverhaaltje",
            "nog een verhaal", "vertel nog een verhaal", "kinderverhaal",
            "ik wil een verhaal", "lees me een verhaal voor",
            # French
            "histoire", "raconte une histoire", "raconte moi une histoire",
            "conte", "histoire pour enfants", "encore une histoire",
            "je veux une histoire", "lis moi une histoire",
        ],
    },
    {
        "name": "dice",
        "fn": skill_dice,
        "aliases": ["roll", "roll dice", "roll the dice", "d6", "d20"],
    },
    {
        "name": "flip",
        "fn": skill_flip,
        "aliases": ["coin", "coin flip", "flip coin", "heads or tails"],
    },
]

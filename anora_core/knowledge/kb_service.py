"""Belgium knowledge base service and NLU helpers.

BelgiumKBService — thin query wrapper over the Belgium KB dictionary.
SimpleNLU — pattern-based multilingual intent detection for Belgium topics.

Moved from anora_extensions.py in Phase 0B.4.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple


class SimpleNLU:
    """Pattern-based intent detection with multilingual support"""

    INTENT_PATTERNS = [
        (re.compile(r"doctor|appointment|gp|huisarts|m\u00e9decin|rendez.vous|mutualit|clinic|specialist|healthcare|medical|psychiatrist", re.I), "appointment_doctor"),
        (re.compile(r"\btaxes?\b|belasting|imp\u00f4t|impot|myminfin|tax.on.web|aangifte|d\u00e9claration|payroll|salary|company|self.employ|freelance", re.I), "tax"),
        (re.compile(r"gemeente|commune|municipality|register.*address|adres.*registr|domicile|verhuiz|d\u00e9m\u00e9nag|passport|birth|marriage|death", re.I), "municipality"),
        (re.compile(r"\btrain\b|\bbus\b|sncb|nmbs|de.lijn|stib|mivb|\btec\b|transport|metro|tram|bike|v\u00e9lo|ticket|abonnement|pass", re.I), "transport"),
        (re.compile(r"pharmacy|apotheek|pharmacie|wachtapotheek|pharmacie.de.garde|duty.pharmacy|night.pharmacy|medicine|m\u00e9dicament|prescription|emergency", re.I), "pharmacy_duty"),
        (re.compile(r"holiday|feestdag|cong[e\u00e9]|vakantie|school.*clos|school.*vrij|vacances|bank.holiday|public.holiday|easter|christmas|carnival", re.I), "holidays"),
        (re.compile(r"ebox|e-box|digital.mailbox|myebox|government.mail|official.documents|brievenbus|bo\u00eete", re.I), "ebox"),
        (re.compile(r"housing|house|apartment|rent|rental|lease|wonen|huis|appartement|huren|logement|maison|louer|bail|deposit|landlord|tenant", re.I), "housing"),
        (re.compile(r"\bwork\b|job|employment|contract|salary|wage|employee|employer|werken|baan|arbeid|travail|emploi|contrat|salaire|contractual", re.I), "work"),
        (re.compile(r"benefit|allowance|unemploy|welfare|uitkering|steun|werkloosheid|allocatie|prestation|allocation|ch\u00f4mage|aide|social|\baid\b", re.I), "social_benefits"),
        (re.compile(r"\bbank\b|account|card|debit|credit|transfer|loan|mortgage|saving|banking|bankrekening|kaart|lening|hypoth\u00e8que|banque|compte|pr\u00eat", re.I), "banking"),
        (re.compile(r"job|employment.agency|employment.service|vdab|forem|actiris|agency|recruiter|werving|uitzending|agence|placement", re.I), "employment_agencies"),
        (re.compile(r"school|education|university|student|diploma|training|course|exam|onderwijs|universiteit|\u00e9cole|\u00e9ducation|universit\u00e9|cours", re.I), "education"),
        (re.compile(r"cyber|phishing|malware|virus|ransomware|\bscam\b|\bhack\b|hacker|identity.theft|data.breach|online.safety|internet.safety|\bfraud\b|\bfraude\b|oplichting|arnaque|\bspam\b|cyberbeveiliging|cybers\u00e9curit\u00e9|piratage|ran\u00e7ongiciel|hame\u00e7onnage|wachtwoord.veilig|mot.de.passe|safeonweb", re.I), "cybersecurity"),
        (re.compile(r"set.language.*(nl|dutch|nederlands|flemish)|naar.nederlands|taal.*nl", re.I), "set_language_nl"),
        (re.compile(r"set.language.*(fr|french|fran\u00e7ais|francais)|naar.fr|taal.*fr", re.I), "set_language_fr"),
        (re.compile(r"set.language.*(en|english|anglais|engels)|naar.en|taal.*en", re.I), "set_language_en"),
    ]

    _NL_MARKERS = frozenset([
        "gemeente", "belasting", "aangifte", "huisarts", "verhuiz", "trein",
        "apotheek", "wachtapotheek", "vakantie", "feestdag", "brievenbus", "huis", "huren",
        "werk", "baan", "loon", "bank", "school", "onderwijs", "student",
        "cyberbeveiliging", "oplichting", "wachtwoord", "verdacht",
        "ik", "een", "hoe", "wat", "mijn", "voor",
    ])
    _FR_MARKERS = frozenset([
        "commune", "imp\u00f4t", "impot", "m\u00e9decin", "d\u00e9m\u00e9nag", "pharmacie", "garde",
        "cong\u00e9", "conge", "vacances", "bo\u00eete", "boite", "maison", "louer",
        "travail", "emploi", "salaire", "banque", "compte", "\u00e9cole", "\u00e9ducation", "\u00e9tudiant",
        "cybers\u00e9curit\u00e9", "arnaque", "hame\u00e7onnage", "piratage",
        "je", "mon", "ma", "comment",
    ])

    def parse(self, text: str) -> Dict:
        text_lower = text.lower()
        words = re.findall(r"[a-z\u00e0\u00e2\u00e4\u00e9\u00e8\u00ea\u00eb\u00ee\u00ef\u00f4\u00f9\u00fb\u00fc\u00e7]+", text_lower)
        nl_score = sum(1 for w in words if w in self._NL_MARKERS)
        fr_score = sum(1 for w in words if w in self._FR_MARKERS)
        if nl_score > fr_score:
            language = "nl"
        elif fr_score > nl_score:
            language = "fr"
        else:
            language = "en"

        for pattern, intent in self.INTENT_PATTERNS:
            if pattern.search(text):
                return {"intent": intent, "language": language, "text": text, "confidence": 0.8}

        return {"intent": "unknown", "language": language, "text": text, "confidence": 0.0}


class BelgiumKBService:
    """Query the Belgium knowledge base"""

    def __init__(self, kb: Dict):
        self.kb = kb

    def lookup(self, topic: str, language: str = "en") -> Optional[str]:
        entry = self.kb.get(topic)
        if not entry:
            return None
        return entry.get(language) or entry.get("en")

    def search(self, query: str, language: str = "en") -> List[Tuple[str, str]]:
        results = []
        query_lower = query.lower()
        for topic, data in self.kb.items():
            if any(k in query_lower for k in data.get("keywords", [])):
                text = data.get(language) or data.get("en", "")
                if text:
                    results.append((topic, text))
        return results

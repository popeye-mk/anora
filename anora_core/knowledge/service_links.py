"""
Service integration links — Belgium external service directory.

Canonical home for ServiceLink and IntegrationService.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass
class ServiceLink:
    """External service integration"""
    service_name: str
    url: str
    description: str
    keywords: List[str]

    def matches(self, query: str) -> bool:
        return any(kw.lower() in query.lower() for kw in self.keywords)


class IntegrationService:
    """Connect Jarvis to external Belgium services"""

    LINKS = [
        # PORTALS & GENERAL
        ServiceLink("belgium.be", "https://www.belgium.be", "Belgium official portal",
                   ["belgium portal", "official", "government", "info"]),

        # TAXES
        ServiceLink("Tax-on-web", "https://myminfin.be", "Annual tax declaration online - Login with eID/itsme",
                   ["tax", "belasting", "impot", "myminfin", "tax-on-web", "aangifte", "declaration"]),
        ServiceLink("FPS Finance", "https://finances.belgium.be", "Belgian finance ministry - Tax info",
                   ["fps finance", "fod financien", "spf finances", "finance", "tax"]),

        # HEALTHCARE
        ServiceLink("Belgian Health Portal", "https://sante.belgium.be", "Healthcare information",
                   ["health", "healthcare", "medical", "doctor", "gezondheidszorg"]),
        ServiceLink("Mutuality Finder", "https://www.belgium.be/en/health", "Find your mutuality insurance",
                   ["mutuality", "insurance", "mutualiteit", "mutualite", "assurance"]),

        # TRANSPORT
        ServiceLink("SNCB/NMBS", "https://www.belgiantrain.be", "Belgian railways - Tickets & schedules",
                   ["train", "sncb", "nmbs", "railway", "belgiantrain", "trein"]),
        ServiceLink("De Lijn", "https://www.delijn.be", "Flanders public transport - Bus & tram",
                   ["de lijn", "flanders bus", "bus flanders", "vlaanderen", "vervoer"]),
        ServiceLink("TEC", "https://www.letec.be", "Wallonia public transport - Buses",
                   ["tec", "wallonia transport", "wallonia bus", "wallonie", "vervoer"]),
        ServiceLink("STIB/MIVB", "https://www.stib-mivb.be", "Brussels public transport - Metro/Tram/Bus",
                   ["stib", "mivb", "brussels transport", "brussels metro", "brussel", "vervoer"]),
        ServiceLink("Villo", "https://www.villo.be", "Brussels bike sharing",
                   ["villo", "bike", "bicycle", "sharing", "fiets"]),

        # EMPLOYMENT
        ServiceLink("VDAB", "https://www.vdab.be", "Flanders employment service - Job search & training",
                   ["vdab", "job flanders", "work flanders", "employment", "work", "job", "werk"]),
        ServiceLink("Actiris", "https://www.actiris.brussels", "Brussels employment office - Job matching",
                   ["actiris", "job brussels", "work brussels", "employment", "work", "job"]),
        ServiceLink("Forem", "https://www.leforem.be", "Wallonia employment service - Training & jobs",
                   ["forem", "job wallonia", "work wallonia", "employment", "work", "job", "travail"]),

        # DIGITAL IDENTITY & SECURITY
        ServiceLink("itsme", "https://www.itsme-id.com", "Digital ID app - Login for Belgium services",
                   ["itsme", "digital id", "mobile id", "authentication", "login", "eID"]),
        ServiceLink("eID", "https://www.eid.belgium.be", "Belgian electronic ID card info",
                   ["eid", "id card", "electronic", "identification", "identiteitskaart"]),

        # GOVERNMENT SERVICES
        ServiceLink("eBox", "https://www.myebox.be", "Digital government mailbox - Official documents",
                   ["ebox", "e-box", "digital mailbox", "myebox", "government mail", "official documents", "brievenbus"]),
        ServiceLink("Dofi", "https://dofi.ibz.be", "Belgian immigration portal - Residence permits",
                   ["immigration", "alien office", "residence permit", "dofi", "visa", "immigration"]),

        # PHARMACIES
        ServiceLink("Apotheek.be", "https://www.apotheek.be", "Duty pharmacy finder Flanders",
                   ["pharmacy flanders", "apotheek", "wachtapotheek", "duty pharmacy", "night pharmacy", "apotheek"]),
        ServiceLink("Pharmacie.be", "https://www.pharmacie.be", "Duty pharmacy finder Wallonia/Brussels",
                   ["pharmacy wallonia", "pharmacie", "pharmacie de garde", "pharmacie de nuit", "pharmacie"]),

        # HOUSING & REAL ESTATE
        ServiceLink("Immoweb", "https://www.immoweb.be", "Property listings - Rent & buy",
                   ["housing", "house", "apartment", "rent", "rental", "property", "immobilier", "logement"]),
        ServiceLink("Vlan", "https://www.vlan.be", "Housing information - Flanders",
                   ["housing flanders", "wonen vlaanderen", "housing", "rent"]),
        ServiceLink("Walloon Housing", "https://www.wallonie.be/housing", "Housing info - Wallonia",
                   ["housing wallonia", "wonen wallonie", "housing", "rent"]),

        # BANKING
        ServiceLink("ING Belgium", "https://www.ing.be", "ING bank Belgium",
                   ["ing", "bank", "account", "banking", "credit", "savings"]),
        ServiceLink("KBC", "https://www.kbc.be", "KBC bank Belgium",
                   ["kbc", "bank", "account", "banking", "credit"]),
        ServiceLink("BNP Paribas", "https://www.bnpparibas.be", "BNP Paribas Belgium",
                   ["bnp", "bank", "account", "banking", "credit"]),
        ServiceLink("Argenta", "https://www.argenta.be", "Argenta bank Belgium",
                   ["argenta", "bank", "account", "banking", "savings"]),

        # SOCIAL SECURITY & BENEFITS
        ServiceLink("RVA/ONEM", "https://www.rva.be", "Unemployment benefits administration",
                   ["unemployment", "onem", "rva", "benefit", "allowance", "werkloosheid", "uitkering"]),
        ServiceLink("Social Security", "https://www.ms.belgium.be", "Belgian Social Security services",
                   ["social security", "benefit", "allowance", "sociale zekerheid", "voordeel"]),
        ServiceLink("Family Allowances", "https://www.famifed.be", "Family allowances info",
                   ["family allowance", "kinderbijslag", "allocation familiale", "children", "family"]),

        # EDUCATION
        ServiceLink("KU Leuven", "https://www.kuleuven.be", "KU Leuven University - Flanders",
                   ["university", "education", "ku leuven", "student", "study", "onderwijs"]),
        ServiceLink("UGent", "https://www.ugent.be", "Ghent University - Flanders",
                   ["university", "education", "ugent", "ghent", "student", "study"]),
        ServiceLink("VUB", "https://www.vub.be", "VU Brussels - Flanders",
                   ["university", "education", "vub", "brussels", "student", "study"]),
        ServiceLink("ULB", "https://www.ulb.be", "Université Libre de Bruxelles - Brussels",
                   ["university", "education", "ulb", "brussels", "student", "study", "universite"]),
        ServiceLink("UCL", "https://www.uclouvain.be", "UCL - Wallonia",
                   ["university", "education", "ucl", "student", "study", "universite"]),
        ServiceLink("UMons", "https://www.umons.ac.be", "University of Mons - Wallonia",
                   ["university", "education", "umons", "mons", "student", "study"]),
        ServiceLink("Belgian Education Portal", "https://www.belgium.be/education", "Education information",
                   ["education", "school", "training", "onderwijs", "school", "cours"]),

        # CYBERSECURITY
        ServiceLink("Safeonweb", "https://www.safeonweb.be", "Belgian cyber threat alerts and safety guides",
                   ["cyber", "phishing", "malware", "scam", "hack", "safeonweb", "online safety", "internet safety", "virus", "ransomware"]),
        ServiceLink("CERT-BE", "https://cert.be", "Belgian national cyber emergency team - Report incidents",
                   ["cert", "cyber incident", "cyber emergency", "hack", "data breach", "cyberattack"]),
        ServiceLink("Report Phishing", "https://www.safeonweb.be/en/report-suspicious-message", "Forward phishing to suspect@safeonweb.be",
                   ["phishing", "suspect", "suspicious email", "verdacht", "hameçonnage"]),
        ServiceLink("CCB Cybersecurity", "https://ccb.belgium.be", "Centre for Cybersecurity Belgium",
                   ["ccb", "cybersecurity belgium", "cyber policy", "cyberbeveiliging", "cybersécurité"]),
        ServiceLink("Safeonweb@Work", "https://atwork.safeonweb.be", "Free security scans for Belgian businesses",
                   ["business security", "company security", "security scan", "atwork", "bedrijfsbeveiliging"]),
        ServiceLink("Meldpunt", "https://meldpunt.belgie.be", "Report online fraud and scams in Belgium",
                   ["fraud", "fraude", "scam", "oplichting", "arnaque", "meldpunt", "report"]),
    ]

    @staticmethod
    def find_relevant_links(query: str) -> List[Tuple[ServiceLink, str]]:
        """Find matching service links for a query"""
        matches = []
        for link in IntegrationService.LINKS:
            if link.matches(query):
                matches.append((link, link.url))
        return matches

    @staticmethod
    def format_link_response(topic: str, language: str, query: str) -> Optional[str]:
        """Format response with relevant service links"""
        links = IntegrationService.find_relevant_links(query)

        if not links:
            return None

        link_text = {
            "en": "Relevant resources:",
            "nl": "Relevante resources:",
            "fr": "Ressources pertinentes:",
        }

        response = link_text.get(language, "Relevant resources:")
        for link, url in links[:3]:  # Limit to 3 links
            response += f"\n• {link.description}: {url}"

        return response

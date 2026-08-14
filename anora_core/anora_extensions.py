"""
Anora Extensions — Cross-cutting integration glue & compatibility layer.

Defined here (integration glue that spans multiple domains):
  IntentRouter, JarvisCoreEnhanced, BELGIUM_KB (inline knowledge data).

Re-exported for backward compatibility (canonical homes elsewhere):
  ResponseTemplate                                     → anora_core.knowledge.response_templates
  ServiceLink, IntegrationService                      → anora_core.knowledge.service_links
  ErrorRecovery                                        → anora_core.runtime.error_recovery
  ConversationTurn, SessionMemory, SessionMemoryStore  → anora_core.conversation
  UserProfile, UserProfileStore                        → anora_core.profile
  SimpleNLU, BelgiumKBService                          → anora_core.knowledge
"""

from __future__ import annotations

from typing import Dict


# ============================================================
# COMPAT RE-EXPORT — ResponseTemplate  (canonical: anora_core.knowledge.response_templates)
# ============================================================

from anora_core.knowledge.response_templates import ResponseTemplate  # noqa: F401


# ============================================================
# COMPAT RE-EXPORT — ServiceLink, IntegrationService  (canonical: anora_core.knowledge.service_links)
# ============================================================

from anora_core.knowledge.service_links import ServiceLink          # noqa: F401
from anora_core.knowledge.service_links import IntegrationService   # noqa: F401


# ============================================================
# COMPAT RE-EXPORT — ErrorRecovery  (canonical: anora_core.runtime.error_recovery)
# ============================================================

from anora_core.runtime.error_recovery import ErrorRecovery  # noqa: F401


# ============================================================
# COMPAT RE-EXPORTS — Session memory  (canonical: anora_core.conversation)
# ============================================================

from anora_core.conversation.history import ConversationTurn          # noqa: F401
from anora_core.conversation.session_store import SessionMemory       # noqa: F401
from anora_core.conversation.session_store import SessionMemoryStore  # noqa: F401


# ============================================================
# BELGIUM KNOWLEDGE BASE - EXPANDED (13 TOPICS)
# ============================================================

BELGIUM_KB: Dict = {
    # EXISTING 7 TOPICS - EXPANDED WITH MORE VARIATIONS
    "appointment_doctor": {
        "keywords": ["doctor", "gp", "huisarts", "médecin", "appointment", "afspraak", "rendez-vous", "mutuality", "mutualiteit", "mutualité", "healthcare", "medical", "clinic", "consultation", "specialist", "psychiatrist"],
        "en": "To book a doctor appointment in Belgium, find a GP, call or visit their clinic. Costs are partially reimbursed via your mutuality (CM, Partena, Helan, etc.). First consultation: €20-30. Always bring your eID card. For emergencies, call 112 or visit ER. Some GPs offer evening/weekend hours.",
        "nl": "Maak een afspraak bij je huisarts in je buurt of kies een specialist. Kosten worden deels terugbetaald via je mutualiteit (CM, Partena, Helan, etc.). Eerste consult: €20-30. Breng altijd je ID-kaart mee. Voor noodgevallen: bel 112 of ga naar spoedeisende hulp. Veel huisartsen hebben avond-/weekenduren.",
        "fr": "Pour prendre rendez-vous chez le médecin, trouvez un généraliste dans votre quartier ou choisissez un spécialiste. Les frais sont partiellement remboursés via votre mutualité (CM, Partena, Helan, etc.). Première consultation: €20-30. Apportez toujours votre carte d'identité. Pour urgences: appelez 112 ou allez aux urgences. De nombreux médecins ont des horaires en soirée et week-end.",
    },
    "tax": {
        "keywords": ["tax", "belasting", "impôt", "impot", "aangifte", "déclaration", "myminfin", "tax-on-web", "payroll", "salary", "company", "self-employed", "freelance"],
        "en": "File Belgian taxes online via Tax-on-web (myminfin.be). Deadline: end of June (or mid-July if electronic). Needed: salary slips, employer forms. Login with eID or itsme app. System pre-fills employer data. Penalties after deadline. Refunds usually within 2-3 months. Self-employed? Special forms and quarterly payments. Company taxes? Check FPS Finance site.",
        "nl": "Dien Belgische belastingaangifte in via Tax-on-web (myminfin.be). Deadline: eind juni (of midden juli bij elektronische indiening). Nodig: salarisbonnen, werkgeversformulieren. Log in met eID of itsme-app. Systeem vult werkgeversgegevens in. Boetes na deadline. Terugbetalingen meestal binnen 2-3 maanden. Zelfstandige? Speciale formulieren en driemaandelijkse betalingen. Vennootschapsbelasting? Check FOD Financiën site.",
        "fr": "Déposez votre déclaration d'impôts belge en ligne via Tax-on-web (myminfin.be). Délai: fin juin (ou mi-juillet si dépôt électronique). Nécessaire: fiches de paie, formulaires employeur. Connectez-vous avec eID ou app itsme. Le système pré-remplit les données employeur. Pénalités après date limite. Les remboursements se font généralement dans 2-3 mois. Travailleur indépendant? Formulaires spéciaux et paiements trimestriels. Impôts des sociétés? Consultez le site SPF Finances.",
    },
    "municipality": {
        "keywords": ["municipality", "commune", "gemeente", "address", "registration", "civil", "domicile", "inschrijven", "birth", "marriage", "death", "passport", "id card"],
        "en": "Municipalities handle address registration (must register within 8 days of moving), ID cards, passports, and civil documents. Services: birth/marriage/death certificates, family records, residence permits. Bring: eID, proof of address (utility bill, rental contract). Appointment usually required. Hours: 9-12, 14-17 (closed Wednesday evening). Lost ID? Apply for replacement at municipality.",
        "nl": "Gemeenten regelen adresregistratie (inschrijven binnen 8 dagen na verhuizing), ID-kaarten, paspoorten en burgerlijke stukken. Diensten: geboorte-/huwelijks-/overlijdensbewijzen, familieregisters, verblijfsvergunningen. Meebrengen: eID, adresbewijs (energierekening, huurovereenkomst). Afspraak meestal verplicht. Uren: 9-12, 14-17 (woensdag avond gesloten). Verloren ID? Vraag vervanging bij gemeente aan.",
        "fr": "Les communes gèrent l'enregistrement d'adresse (inscription dans les 8 jours après déménagement), cartes d'identité, passeports et documents civils. Services: certificats de naissance/mariage/décès, registres familiaux, permis de séjour. Apportez: eID, preuve d'adresse (facture services, contrat location). Rendez-vous généralement requis. Horaires: 9-12, 14-17 (fermé mercredi soir). Carte d'identité perdue? Demandez un remplacement à la commune.",
    },
    "transport": {
        "keywords": ["train", "bus", "sncb", "nmbs", "de lijn", "stib", "mivb", "tec", "transport", "metro", "tram", "bike", "vélo", "ticket", "pass", "abonnement"],
        "en": "Belgium transport varies by region. NMBS/SNCB: trains nationwide. Flanders: De Lijn buses/trams. Wallonia: TEC buses. Brussels: STIB/MIVB metro/tram/bus. Tickets: single, day passes, monthly subscriptions. Student cards (30% off). Corporate discounts available. Bikes: Villo (Brussels), Blue-bike (rentals across Belgium). Plan journey: SNCB.be, delijn.be, letec.be, stib-mivb.be",
        "nl": "Belgisch vervoer verschilt per regio. NMBS/SNCB: treinen landelijk. Vlaanderen: De Lijn bussen/trams. Wallonië: TEC bussen. Brussel: STIB/MIVB metro/tram/bus. Tickets: enkele, dagkaarten, maandabonnementen. Studentenkaarten (30% korting). Bedrijfskorting beschikbaar. Fietsen: Villo (Brussel), Blue-bike (verhuur over België). Plan reis: NMBS.be, delijn.be, letec.be, stib-mivb.be",
        "fr": "Les transports en Belgique varient par région. NMBS/SNCB: trains nationaux. Flandre: bus/tram De Lijn. Wallonie: bus TEC. Bruxelles: métro/tram/bus STIB/MIVB. Tickets: simples, passes jour, abonnements mensuels. Cartes étudiants (30% réduction). Réductions entreprise disponibles. Vélos: Villo (Bruxelles), Blue-bike (location partout en Belgique). Planifier trajet: SNCB.be, delijn.be, letec.be, stib-mivb.be",
    },
    "pharmacy_duty": {
        "keywords": ["pharmacy", "apotheek", "pharmacie", "wachtapotheek", "pharmacie de garde", "duty pharmacy", "night pharmacy", "open pharmacy", "medicine", "médicament", "prescription", "emergency"],
        "en": "Duty pharmacy (24/7) available every day. Find it: apotheek.be (Flanders) call 0900 10 500 or pharmacie.be (Wallonia/Brussels). Address posted on every pharmacy door. During regular hours: most pharmacies open 9-18 (closed Sunday). Emergency: look for green cross illuminated at night. Prescriptions from doctors required. Bring: ID, insurance card. Some medicines need authorization from mutuality.",
        "nl": "Wachtapotheek (24/7) elke dag beschikbaar. Vind het: apotheek.be (Vlaanderen) bel 0900 10 500 of pharmacie.be (Brussel/Wallonië). Adres op elke apothekendeur. Normale uren: meeste apotheken geopend 9-18 (zondag gesloten). Noodgeval: groene kruis verlicht 's nachts. Recepten van dokter nodig. Meebrengen: ID, verzekeringkaart. Sommige medicijnen hebben toestemming mutualiteit nodig.",
        "fr": "Pharmacie de garde (24h/24) disponible tous les jours. Trouvez-la: pharmacie.be (Wallonie/Bruxelles, appel gratuit) ou apotheek.be (Flandre). Adresse affichée sur chaque porte de pharmacie. Heures régulières: plupart des pharmacies ouvertes 9-18 (fermé dimanche). Urgence: cherchez croix verte illuminée la nuit. Ordonnances du médecin nécessaires. Apportez: ID, carte assurance. Certains médicaments nécessitent autorisation mutualité.",
    },
    "holidays": {
        "keywords": ["holiday", "feestdag", "conge", "congé", "vakantie", "school closed", "vacances", "public holiday", "bank holiday", "national day", "easter", "christmas", "carnival"],
        "en": "Belgian national holidays (all regions): Jan 1 (New Year), Easter Monday, May 1 (Labour Day), Ascension, Whit Monday, Jul 21 (National Day), Aug 15, Nov 1, Nov 11 (Armistice), Dec 25 (Christmas). School holidays differ by community: autumn (~Oct 30), Christmas (~Dec 22-Jan 6), carnival (~Feb), Easter (~April), summer (Jul-Aug). Regional: Jul 11 (Flanders), Sep 27 (Wallonia), May 9 (Brussels). Banks close on national holidays.",
        "nl": "Belgische nationale feestdagen (alle regio's): 1 jan (Nieuwjaarsdag), Paasmaandag, 1 mei (Dag van de Arbeid), Hemelvaartsdag, Pinkstermaandag, 21 jul (Nationale Feestdag), 15 aug, 1 nov, 11 nov (Wapenstilstand), 25 dec (Kersdag). Schoolvakanties per taalgemeenschap: herfst (~30 okt), kerst (~22 dec-6 jan), krokusvakantie (~feb), paas (~april), zomer (jul-aug). Regionaal: 11 jul (Vlaanderen), 27 sep (Wallonië), 9 mei (Brussel). Banken gesloten op nationale feestdagen.",
        "fr": "Jours fériés belges (toutes régions): 1 jan (Jour de l'an), Lundi de Pâques, 1 mai (Fête du Travail), Ascension, Lundi de Pentecôte, 21 juil (Fête Nationale), 15 août, 1 nov, 11 nov (Armistice), 25 déc (Noël). Vacances scolaires par communauté: toussaint (~30 oct), Noël (~22 déc-6 jan), carnaval (~fév), Pâques (~avril), été (juil-août). Régional: 11 juil (Flandre), 27 sep (Wallonie), 9 mai (Bruxelles). Banques fermées jours fériés nationaux.",
    },
    "ebox": {
        "keywords": ["ebox", "e-box", "digital mailbox", "myebox", "government mail", "official documents", "digitale brievenbus", "boite aux lettres", "eID", "itsme", "authentication"],
        "en": "eBox (myebox.be) is Belgium's official digital government mailbox. Activation: Login with eID card or itsme app. Senders include: FPS Finance (taxes), Social Security (benefits), Insurance companies, Municipalities. Documents received: tax assessments, pension info, family allowances, social benefits. Set notification preferences. Keep account active (login monthly). Secure: 256-bit encryption. First time? Allow 24-48 hours for activation.",
        "nl": "eBox (myebox.be) is de officiële digitale overheidsbrievenbus van België. Activering: Log in met eID-kaart of itsme-app. Afzenders: FOD Financiën (belastingen), Sociale Zekerheid (uitkeringen), Verzekeringsbedrijven, Gemeenten. Ontvangen documenten: belastingaanslagen, pensioeninformatie, kinderbijslagen, sociale voordelen. Stel meldingsvoorkeuren in. Account actief houden (maandelijks inloggen). Beveiligd: 256-bits versleuteling. Eerste keer? Activering duurt 24-48 uur.",
        "fr": "eBox (myebox.be) est la boîte aux lettres numérique officielle du gouvernement belge. Activation: Connectez-vous avec carte eID ou app itsme. Expéditeurs: SPF Finances (impôts), Sécurité Sociale (allocations), Sociétés d'assurance, Communes. Documents reçus: avis d'imposition, informations retraite, allocations familiales, prestations sociales. Configurez préférences de notification. Gardez le compte actif (connexion mensuelle). Sécurisé: chiffrement 256 bits. Première fois? L'activation prend 24-48 heures.",
    },

    # NEW 6 TOPICS
    "housing": {
        "keywords": ["housing", "house", "apartment", "rent", "rental", "lease", "wonen", "huis", "appartement", "huren", "logement", "maison", "louer", "bail", "deposit", "landlord", "tenant"],
        "en": "Renting in Belgium: Lease typically 3 years (renewable). Deposit (1-2 months rent) must be held in protected account. Rental contract must include: rent amount, charges, maintenance responsibilities. Tenant rights: habitability, repairs, privacy. Landlord must maintain property. Early exit allowed with 3-month notice. Register lease with municipality. For disputes: contact regional housing ombudsman. Buy? Check notary fees (5-8% of price). Mortgage rate: 2.5-4% currently.",
        "nl": "Huren in België: Huurovereenkomst meestal 3 jaar (hernieuwbaar). Borg (1-2 maanden huur) moet op beschermde rekening. Contract moet bevatten: huurbedrag, lasten, onderhoudsverdeling. Huurder-rechten: bewoonbaarheid, reparaties, privacy. Verhuurder onderhoudt pand. Vervroegd vertrek met 3 maanden opzegging. Huurovereenkomst inschrijven bij gemeente. Bij geschillen: contact regionale woningombudsman. Kopen? Notariskosten controleren (5-8% prijs). Hypotheekrente: momenteel 2,5-4%.",
        "fr": "Louer en Belgique: Bail généralement 3 ans (renouvelable). Dépôt (1-2 mois loyer) doit être tenu en compte protégée. Contrat doit inclure: montant loyer, charges, répartition entretien. Droits locataire: habitabilité, réparations, intimité. Propriétaire maintient immeuble. Rupture anticipée avec préavis 3 mois. Enregistrer bail à commune. Litiges: contact ombudsman logement régional. Acheter? Vérifier frais notaire (5-8% prix). Taux hypothécaire: 2,5-4% actuellement.",
    },
    "work": {
        "keywords": ["work", "job", "employment", "contract", "salary", "wage", "employee", "employer", "werken", "baan", "arbeid", "contract", "loon", "werkgever", "travail", "emploi", "contrat", "salaire"],
        "en": "Employment in Belgium: Standard work week = 38 hours. Minimum wage: ~€1,750/month (2024). Employment contract types: indefinite, fixed-term, probation (2 months max). Statutory holidays: 20 days/year minimum. Sick leave: paid by employer (up to 3 days), then Social Security. Union membership: common (negotiated wages/benefits). Pension system: employer+employee contributions (mandatory). Public holidays paid. Unemployment benefits: available after job loss (if contributions met).",
        "nl": "Werk in België: Standaard werkweek = 38 uur. Minimumloon: ~€1.750/maand (2024). Contracttypen: onbepaald, bepaald, proeftijd (max 2 maanden). Wettelijke vakantie: 20 dagen/jaar minimum. Ziek verlof: betaald door werkgever (tot 3 dagen), daarna Sociale Zekerheid. Vakbondslidmaatschap: gangbaar (onderhandeide lonen/voordelen). Pensioenstelsel: werkgever+werknemer bijdragen (verplicht). Feestdagen betaald. Werkloosheidsuitkeringen: beschikbaar na werkverweş (bij voldoende bijdragen).",
        "fr": "Emploi en Belgique: Semaine standard = 38 heures. Salaire minimum: ~€1.750/mois (2024). Types contrats: indéterminé, déterminé, période probatoire (max 2 mois). Congés légaux: 20 jours/an minimum. Congé maladie: payé par employeur (jusqu'à 3 jours), puis Sécurité Sociale. Adhésion syndicale: courante (salaires/avantages négociés). Système retraite: cotisations employeur+salarié (obligatoire). Jours fériés payés. Allocation chômage: disponible après perte emploi (si cotisations suffisantes).",
    },
    "social_benefits": {
        "keywords": ["benefit", "allowance", "unemploy", "welfare", "uitkering", "steun", "werkloosheid", "allocatie", "prestation", "allocation", "chômage", "aide", "social"],
        "en": "Social benefits in Belgium: Unemployment allowance (ONEM/RVA): available if job loss and contributions met. Family allowances: €100-200/month per child (until age 18-25). Disability allowance: for reduced work capacity. Housing benefit: assistance for low-income renters. Winter energy allowance: Oct-Mar for vulnerable groups. Applications: via Social Security office or online. Processing: 2-4 weeks. eBox notification available. Regional variations: contact local social services office.",
        "nl": "Sociale voordelen België: Werkloosheidsuitkering (ONEM/RVA): beschikbaar bij werkverweş en voldoende bijdragen. Kinderbijslag: €100-200/maand per kind (tot 18-25 jaar). Invaliditeitsuitkering: voor verminderde arbeidscapaciteit. Woonsteun: ondersteuning voor lage-inkomsten huurders. Winterenergie-uitkering: okt-mrt voor kwetsbare groepen. Aanvragen: via kantoor Sociale Zekerheid of online. Verwerking: 2-4 weken. eBox-kennisgeving beschikbaar. Regionale verschillen: contact lokaal sociaal diensten kantoor.",
        "fr": "Prestations sociales Belgique: Allocation chômage (ONEM/RVA): disponible après perte emploi et cotisations suffisantes. Allocations familiales: €100-200/mois par enfant (jusqu'à 18-25 ans). Allocation invalidité: pour capacité réduite. Aide logement: assistance locataires revenus faibles. Allocation hiver énergie: oct-mar pour groupes vulnérables. Demandes: via bureau Sécurité Sociale ou en ligne. Traitement: 2-4 semaines. Notification eBox disponible. Variations régionales: contact bureau services sociaux local.",
    },
    "banking": {
        "keywords": ["bank", "account", "card", "debit", "credit", "transfer", "loan", "mortgage", "saving", "banking", "bankrekening", "kaart", "lening", "hypotheek", "banque", "compte", "carte", "prêt"],
        "en": "Banking in Belgium: Main banks: BNP Paribas, ING, KBC, Argenta. Opening account: Requires eID, proof of address, employment/pension proof. Standard fees: €50-150/year. Debit card: standard, free or low cost. Credit: interest rates 8-15% (check terms). Mortgages: typical rate 2.5-4%, term 15-25 years, down payment 10-20% minimum. Transfers: IBAN-based, 1-2 days processing. eID banking access available. Fraud protection: 3D secure verification.",
        "nl": "Bancairwezen België: Grote banken: BNP Paribas, ING, KBC, Argenta. Rekening openen: Vereist eID, adresbewijs, werkgever/pensioen bewijs. Standaard kosten: €50-150/jaar. Debetkaart: standaard, gratis of laag kostprijs. Krediet: rentetarief 8-15% (voorwaarden controleren). Hypotheken: typisch tarief 2,5-4%, termijn 15-25 jaar, aanbetaling 10-20% minimum. Overschrijvingen: IBAN-gebaseerd, 1-2 dagen verwerking. eID bankier toegang beschikbaar. Fraudebescherming: 3D-beveiligde verificatie.",
        "fr": "Banque en Belgique: Grandes banques: BNP Paribas, ING, KBC, Argenta. Ouverture compte: Nécessite eID, preuve adresse, preuve emploi/pension. Frais standard: €50-150/an. Carte débit: standard, gratuite ou bas coût. Crédit: taux intérêt 8-15% (vérifier conditions). Hypothèques: taux typique 2,5-4%, durée 15-25 ans, apport minimum 10-20%. Virements: basés IBAN, traitement 1-2 jours. Accès banque eID disponible. Protection fraude: vérification 3D sécurisée.",
    },
    "employment_agencies": {
        "keywords": ["job", "employment agency", "employment service", "vdab", "forem", "actiris", "agency", "recruiter", "work", "werving", "uitzending", "travail", "agence", "placement"],
        "en": "Employment agencies in Belgium: VDAB (Flanders): vdab.be for jobs, training, CV help. Forem (Wallonia): leforem.be for employment services. Actiris (Brussels): actiris.brussels for job matching. Private agencies: staffing, temporary work, permanent placement. Services typically free (funded by government). Register: bring eID, proof of residence. Job search support: CV review, interview prep. Training programs: IT, languages, trades available. Most agencies offer remote access to job listings.",
        "nl": "Arbeidsbureaus België: VDAB (Vlaanderen): vdab.be voor banen, training, CV hulp. Forem (Wallonië): leforem.be voor arbeidsdiensten. Actiris (Brussel): actiris.brussels voor werkmatch. Privaatbureaus: uitzending, tempwerk, vaste plaatsing. Diensten meestal gratis (door regering gefinancierd). Inschrijven: breng eID, adresbewijs. Zoekondersteuning: CV check, sollicitatietraining. Trainingen: IT, talen, ambachten beschikbaar. Meeste bureaus bieden online toegang tot vacaturelijsten.",
        "fr": "Agences placement Belgique: VDAB (Flandre): vdab.be pour emplois, formation, aide CV. Forem (Wallonie): leforem.be pour services emploi. Actiris (Bruxelles): actiris.brussels pour matching emploi. Agences privées: intérim, travail temporaire, placement permanent. Services généralement gratuits (financés gouvernement). Inscription: apportez eID, preuve adresse. Support recherche: révision CV, préparation entretien. Programmes formation: IT, langues, métiers disponibles. Plupart agences offrent accès en ligne aux offres.",
    },
    "education": {
        "keywords": ["school", "education", "university", "student", "diploma", "training", "course", "exam", "school", "onderwijs", "universiteit", "student", "diplom", "école", "éducation", "université", "cours"],
        "en": "Education in Belgium: Compulsory age 6-18. Public schooling free (private schools fee-based). Three language communities: Dutch (Flanders), French (Wallonia), German (Liège). Universities: UGent, VUB, KU Leuven (Flanders), ULB, UMons, UCL (Wallonia). Tuition: low for EU citizens (~€1,000/year), private schools higher. Student cards: 30% transport discount. Grants available: income-based, available via regional ministry. Higher education pathways: Bachelor (3y), Master (2y), Doctorate (3-4y). Professional training programs also available.",
        "nl": "Onderwijs België: Verplicht leeftijd 6-18. Openbaar onderwijs gratis (privéscholen tegen betaling). Drie taalgemeenschappen: Nederlands (Vlaanderen), Frans (Wallonië), Duits (Luik). Universiteiten: UGent, VUB, KU Leuven (Vlaanderen), ULB, UMons, UCL (Wallonië). Collegegeld: laag voor EU-burgers (~€1.000/jaar), privéscholen hoger. Studentenkaarten: 30% vervoerskorting. Beurzen beschikbaar: inkomensgebaseerd, via regionaal ministerie. Vervolgonderwijs: Bachelor (3j), Master (2j), Doctoraat (3-4j). Beroepsopleidingsprogramma's ook beschikbaar.",
        "fr": "Éducation Belgique: Obligatoire âge 6-18. Éducation publique gratuite (écoles privées contre frais). Trois communautés linguistiques: Néerlandais (Flandre), Français (Wallonie), Allemand (Liège). Universités: UGent, VUB, KU Leuven (Flandre), ULB, UMons, UCL (Wallonie). Frais scolarité: bas pour citoyens UE (~€1.000/an), écoles privées plus cher. Cartes étudiants: 30% réduction transport. Bourses disponibles: basées revenu, via ministère régional. Formation supérieure: Licence (3an), Master (2an), Doctorat (3-4an). Programmes formation professionnelle aussi disponibles.",
    },
    "cybersecurity": {
        "keywords": ["cyber", "cybersecurity", "phishing", "malware", "virus", "ransomware", "scam", "hack", "hacker", "password", "wachtwoord", "mot de passe", "identity theft", "data breach", "online safety", "internet safety", "fraud", "fraude", "oplichting", "arnaque", "spam", "2fa", "two factor", "firewall", "vpn", "encryption", "cyberbeveiliging", "cybersécurité", "piratage", "rançongiciel", "hameçonnage"],
        "en": "Cybersecurity in Belgium: Report phishing emails to suspect@safeonweb.be (forward the email). Report cyber fraud to local police or online via meldpunt.belgie.be. CERT-BE (cert.be) is Belgium's national cyber emergency team. Safeonweb.be provides alerts and guides on current threats. Tips: use strong unique passwords (12+ chars, mix of letters/numbers/symbols), enable two-factor authentication (2FA) on all accounts, never click links in suspicious emails, verify sender addresses, keep software updated, use antivirus, back up data regularly. For businesses: CCB (Centre for Cybersecurity Belgium) offers free security scans at atwork.safeonweb.be. Belgian Cyber Emergency number: report incidents at cert.be/en/report-incident.",
        "nl": "Cyberbeveiliging in België: Meld phishing-e-mails via suspect@safeonweb.be (stuur de mail door). Meld cyberfraude bij lokale politie of online via meldpunt.belgie.be. CERT-BE (cert.be) is het nationale cyber-noodteam. Safeonweb.be geeft waarschuwingen en gidsen over actuele dreigingen. Tips: gebruik sterke unieke wachtwoorden (12+ tekens, mix van letters/cijfers/symbolen), schakel tweestapsverificatie (2FA) in op alle accounts, klik nooit op links in verdachte e-mails, controleer afzenderadressen, houd software up-to-date, gebruik antivirus, maak regelmatig back-ups. Voor bedrijven: CCB (Centrum voor Cybersecurity België) biedt gratis beveiligingsscans op atwork.safeonweb.be. Cyberincidenten melden: cert.be/nl/meld-een-incident.",
        "fr": "Cybersécurité en Belgique: Signalez les e-mails de phishing à suspect@safeonweb.be (transférez le mail). Signalez la cyberfraude à la police locale ou en ligne via meldpunt.belgie.be. Le CERT-BE (cert.be) est l'équipe nationale d'urgence cyber. Safeonweb.be fournit alertes et guides sur les menaces actuelles. Conseils: utilisez des mots de passe forts et uniques (12+ caractères, mélange lettres/chiffres/symboles), activez l'authentification à deux facteurs (2FA) sur tous les comptes, ne cliquez jamais sur les liens dans les e-mails suspects, vérifiez les adresses d'expéditeur, gardez vos logiciels à jour, utilisez un antivirus, sauvegardez régulièrement vos données. Pour entreprises: le CCB (Centre pour la Cybersécurité Belgique) offre des scans de sécurité gratuits sur atwork.safeonweb.be. Signaler des incidents: cert.be/fr/signaler-un-incident.",
    },
}


# ============================================================
# COMPAT RE-EXPORT — SimpleNLU  (canonical: anora_core.knowledge)
# ============================================================

from anora_core.knowledge.kb_service import SimpleNLU  # noqa: F401


# ============================================================
# COMPAT RE-EXPORTS — User profiles  (canonical: anora_core.profile)
# ============================================================

from anora_core.profile.models import UserProfile        # noqa: F401
from anora_core.profile.store import UserProfileStore    # noqa: F401


# ============================================================
# COMPAT RE-EXPORT — BelgiumKBService  (canonical: anora_core.knowledge)
# ============================================================

from anora_core.knowledge.kb_service import BelgiumKBService  # noqa: F401


# ============================================================
# INTENT ROUTER
# ============================================================

class IntentRouter:
    """Route parsed intents to knowledge base responses"""

    _LANG_SWITCH_RESPONSES = {
        "set_language_nl": {
            "en": "Switched to Dutch (Nederlands).",
            "nl": "Overgeschakeld naar Nederlands.",
            "fr": "Passe au neerlandais (Nederlands).",
        },
        "set_language_fr": {
            "en": "Switched to French / Fran\u00e7ais.",
            "nl": "Overgeschakeld naar Frans.",
            "fr": "Pass\u00e9 au fran\u00e7ais.",
        },
        "set_language_en": {
            "en": "Switched to English.",
            "nl": "Overgeschakeld naar Engels.",
            "fr": "Pass\u00e9 \u00e0 l'anglais.",
        },
    }

    _LANG_SWITCH_TARGET = {
        "set_language_nl": "nl",
        "set_language_fr": "fr",
        "set_language_en": "en",
    }

    def __init__(self, kb_service: BelgiumKBService, profile_store: UserProfileStore):
        self.kb = kb_service
        self.profiles = profile_store

    def route(self, user_id: str, parsed: Dict) -> str:
        intent = parsed.get("intent", "unknown")
        language = parsed.get("language", "en")
        profile = self.profiles.get_or_create(user_id)

        # Language switching
        if intent in self._LANG_SWITCH_RESPONSES:
            new_lang = self._LANG_SWITCH_TARGET[intent]
            profile.preferred_language = new_lang
            self.profiles.save_profile(profile)
            return self._LANG_SWITCH_RESPONSES[intent].get(
                language, self._LANG_SWITCH_RESPONSES[intent]["en"]
            )

        # Track topic interest
        if intent not in ("unknown", "fallback") and intent not in profile.topic_interests:
            profile.topic_interests.append(intent)
            self.profiles.save_profile(profile)

        # Try rich response template first
        response = ResponseTemplate.get_response(intent, language)
        if response:
            return response

        # Fall back to KB lookup
        kb_response = self.kb.lookup(intent, language)
        if kb_response:
            return kb_response

        return ResponseTemplate.get_response("fallback", language)


# ============================================================
# ENHANCED ANORA WITH ALL EXTENSIONS
# ============================================================

class JarvisCoreEnhanced:
    """Full Anora with response templates, integration, error recovery, and session memory"""
    
    def __init__(self, profile_path: str = "user_profiles.json",
                 session_path: str = "session_memories"):
        self.nlu = SimpleNLU()
        self.profile_store = UserProfileStore(profile_path)
        self.kb_service = BelgiumKBService(BELGIUM_KB)
        self.router = IntentRouter(self.kb_service, self.profile_store)
        self.session_store = SessionMemoryStore(session_path)
        self.response_template = ResponseTemplate
        self.integration = IntegrationService
        self.error_recovery = ErrorRecovery
    
    def handle_message_enhanced(self, user_id: str, text: str) -> str:
        """Process message with all extensions enabled"""
        
        # Get or create session
        session = self.session_store.get_or_create(user_id)
        profile = self.profile_store.get_or_create(user_id)
        
        # Parse with NLU
        parsed = self.nlu.parse(text)
        language = parsed["language"] or profile.preferred_language
        
        # Check for continuation (same topic continuation)
        is_continuation = session.is_continuation(parsed["intent"])
        
        # Get base response from core
        response = self.router.route(user_id, parsed)
        
        # Enhance with response templates
        context = {"mutuality": "your mutuality"}
        enhanced_response = self.response_template.get_response(
            parsed["intent"], language, context
        )
        
        # Add integration links if relevant
        links = self.integration.format_link_response(parsed["intent"], language, text)
        if links:
            enhanced_response += f"\n\n{links}"
        
        # Record in session
        session.add_turn(text, enhanced_response, parsed["intent"], language, 
                        profile.topic_interests)
        self.session_store.save(user_id)
        
        return enhanced_response
    
    def get_session_context(self, user_id: str) -> Dict:
        """Get current conversation context for user"""
        session = self.session_store.get_or_create(user_id)
        return session.get_context()
    
    def clear_session(self, user_id: str) -> None:
        """Clear user's session"""
        self.session_store.clear_session(user_id)


if __name__ == "__main__":
    # Example usage
    print("=== Response Templates ===")
    response = ResponseTemplate.get_response("appointment_doctor", "en", {"mutuality": "CM"})
    print(f"EN: {response}\n")

    response = ResponseTemplate.get_response("appointment_doctor", "nl", {"mutuality": "Ziekenfondsrijckenborgh"})
    print(f"NL: {response}\n")
    
    print("=== Integration Services ===")
    links = IntegrationService.find_relevant_links("I need train info")
    for link, url in links:
        print(f"• {link.description}: {url}")
    
    print("\n=== Error Recovery ===")
    clarification = ErrorRecovery.clarify_intent("unknown", 0.2, "en", 
                                                 ["tax", "doctor", "transport"])
    print(f"Clarification: {clarification}")
    
    print("\n=== Session Memory ===")
    session = SessionMemory("user123")
    session.add_turn("What about taxes?", "Belgian taxes...", "tax", "en", ["tax"])
    session.add_turn("And transport?", "Belgium transport...", "transport", "en", ["transport"])
    print(f"Context: {session.get_context()}")
    print(f"History: {session.export_history()}")

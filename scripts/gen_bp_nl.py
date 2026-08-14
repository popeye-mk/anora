"""Dutch (Nederlands) content for Anora Buyer Package."""

NL = {
    "title": "ANORA",
    "subtitle1": "Persoonlijke AI-Assistent \u2014 Projectverkoop",
    "subtitle2": "Vertrouwelijk Koperspakket  |  Mei 2026",
    "stats": [
        ("195+", "Vaardigheden"), ("32", "Modules"), ("6.300+", "Tests"),
        ("12+", "AI-Agenten"), ("3+", "Platformen"),
    ],
    "tagline": "Productierijp  \u2022  Zelflerend  \u2022  Belgi\u00eb-native  \u2022  Privacy-first  \u2022  Android-app inbegrepen",
    "exec_summary_title": "Samenvatting",
    "exec_summary": (
        "Anora is een volledig zelf-gehoste, privacy-first persoonlijke AI-assistent gebouwd voor de Belgische en "
        "Benelux-markt. Het combineert spraakinteractie, smart home-automatisering, netwerkbeveiliging, ouderenzorg, "
        "gezondheidsmonitoring en een meertalige kennisbank in \u00e9\u00e9n enkel, productiegehard platform."
    ),
    "exec_summary2": (
        "Het systeem is geschreven in Python (3.12), gebruikt lokale LLM's via Ollama als AI-ruggengraat, en slaat "
        "alle gebruikersgegevens op het apparaat op \u2014 geen cloudabonnement vereist. Met 195+ vaardigheden verdeeld "
        "over 32 modules, 12 gespecialiseerde AI-agenten, volledige drietalige ondersteuning (EN/NL/FR), en een "
        "zelflerend systeem dat zijn eigen bugs kan oplossen en nieuwe vaardigheden kan bouwen, vertegenwoordigt "
        "Anora een aanzienlijke investering in engineering die klaar is voor onmiddellijk gebruik of commercialisering."
    ),
    "what_buying_title": "Wat U Koopt",
    "what_buying_subtitle1": "Een compleet, werkend product \u2014 geen prototype",
    "what_buying_text1": (
        "Anora heeft 4 volledige stabilisatiefasen (19 stappen), 7 ontwikkelingsfasen en 6.300+ geautomatiseerde "
        "tests doorlopen. Elke belangrijke module is functioneel, gedocumenteerd en getest. Dit is geen proof-of-concept."
    ),
    "what_buying_subtitle2": "Een zeldzame niche: Belgi\u00eb-native AI",
    "what_buying_text2": "De meeste AI-assistenten zijn VS-gericht. Anora is specifiek gebouwd voor het Belgische dagelijks leven:",
    "what_buying_bullets2": [
        "Ophaalschema's voor afval per gemeente",
        "Wachtapotheek opzoeken per postcode",
        "Belgische belastingdeadlines en links naar overheidsportalen",
        "Safeonweb.be oplichting-waarschuwingen (Centrum voor Cybersecurity Belgi\u00eb)",
        "Drietalig: Engels, Nederlands, Frans \u2014 automatische taaldetectie",
    ],
    "what_buying_subtitle3": "Privacy en lokale AI \u2014 een groeiende markt",
    "what_buying_text3": (
        "Anora draait volledig op lokale hardware. Geen gebruikersgegevens verlaten het apparaat. Alle geheugenopslag "
        "is versleuteld in rust (Fernet), en de digitale kluis bewaart gevoelige documenten veilig. Dit beantwoordt "
        "direct aan de groeiende bezorgdheid van consumenten over cloud-AI-privacy."
    ),
    "features_title": "Volledig Functieoverzicht",
    "features_headers": ["Module", "Mogelijkheden", "Status"],
    "features_rows": [
        ("Smart Home", "Home Assistant + MQTT, verlichting, thermostaat, sloten, routines, ALS-DAN automatiseringsmotor", "Compleet"),
        ("Netwerkbeveiliging", "ARP-scan, DNS-filter (5,9M+ domeinen), DDoS-detectie, firewallblokkering, dreigingsmonitoring", "Compleet"),
        ("Geheugen & Leren", "FAISS semantisch geheugen, episodisch + procedureel geheugen, auto-leren, meertalig ophalen", "Compleet"),
        ("Ouderenzorg", "Check-in schema's, medicatietracking + escalatie, valdetectie, familiehub", "Compleet"),
        ("Gezondheidsmonitoring", "Vitale waarden (bloeddruk, gewicht, glucose), afspraakplanning, trendanalyse over 30 dagen", "Compleet"),
        ("Noodgevallen & Veiligheid", "Gas/brand/indringerprotocollen, paniekcodewoorden, escalatie naar noodcontacten, Bewakingsmodus", "Compleet"),
        ("Privacy & Kluis", "Fernet-versleuteling, digitale kluis, privacy-audit, noodtoegang familiekluis", "Compleet"),
        ("Oplichting-detectie", "Phishing-analyse, Safeonweb.be live-waarschuwingen, Belgische oplichting-kruisverwijzing", "Compleet"),
        ("Belgische Kennis", "42 drietalige onderwerpen: administratie, gezondheid, transport, huisvesting, onderwijs, energie", "Compleet"),
        ("Zelflerende AI", "FAISS codebase-index, automatische bugfix, vaardigheidsbouwer, rollback bij falen, herstelgeschiedenis", "Compleet"),
        ("Taken & Herinneringen", "Takenlijsten, terugkerende herinneringen, macro's (opdrachtketens)", "Compleet"),
        ("Multi-Gebruiker", "Per-gebruiker profielen, geheugen-isolatie, PIN-authenticatie, rolgebaseerde rechten", "Compleet"),
        ("Spraak & TTS", "Wekwoord, TTS/STT, vereenvoudigde modus, volumecontrole", "Compleet"),
        ("Web & Kennis", "DDG + Wikipedia + webscraping, document Q&A (PDF/DOCX/XLSX), bronvermelding", "Compleet"),
        ("Desktop-app", "Electron-gebaseerde GUI-shell", "Compleet"),
        ("WOL & Connectiviteit", "Wake-on-LAN, internetmonitoring, UPS/stroommonitoring", "Compleet"),
    ],
    "tech_title": "Technische Stack",
    "tech_core_title": "Kerntechnologie\u00ebn",
    "tech_core_bullets": [
        "Python 3.12 \u2014 primaire taal (stabiele .venv inbegrepen)",
        "Ollama \u2014 lokale LLM-runtime (llama3.1:8b standaard; llama3.2:3b voor snelle taken)",
        "FAISS \u2014 vectorgeheugen (sentence-transformers embeddings, schaalt naar miljoenen records)",
        "Home Assistant + MQTT \u2014 smart home-integratie",
        "SQLite \u2014 Belgische kennisbank",
        "Fernet (cryptography) \u2014 versleuteling in rust voor kluis en gevoelige gegevens",
        "Electron \u2014 desktop GUI-shell",
        "HTTPS/TLS \u2014 al het API-verkeer, beveiligingsheaders, CORS vergrendeld",
    ],
    "ai_arch_title": "AI-Architectuur",
    "ai_arch_text": (
        "Anora gebruikt een multi-agent co\u00f6rdinatorpatroon. Een centrale dispatcher routeert elk verzoek naar "
        "de juiste gespecialiseerde agent(en). Agenten werken samen bij complexe vragen (bijv. NetworkAgent + "
        "SafetyAgent voor dreigingsrespons)."
    ),
    "ai_arch_bullets": [
        "12+ domeinagenten: Smart Home, Netwerk, Zorg, Gezondheid, Kennis, Geheugen, Privacy, Profiel, Veiligheid, Conversatie, Workflow, Automatisering",
        "LLM-gebaseerde intentclassificatie routeert vragen naar de juiste agent",
        "Betrouwbaarheidsscore met terugvalketens \u2014 sierlijke degradatie wanneer AI onzeker is",
        "Zelfcorrectielus: Anora detecteert wanneer haar eigen antwoorden zwak zijn en kan opnieuw proberen",
    ],
    "security_title": "Beveiligingsverharding",
    "security_bullets": [
        "Prompt-injectiebeveiliging \u2014 blokkeert rolwisselaanvallen, systeemprompt-extractie, coderingsbypasses",
        "Sessiebewaking \u2014 128-bit sessie-ID's, replay-detectie, gelijktijdige IP-misbruikbescherming",
        "Shell-sanitizer \u2014 valideert alle OS-gerichte invoer (apparaatnamen, IP's, MAC's, paden)",
        "PIN via omgevingsvariabele \u2014 geen leesbare geheimen in configuratiebestanden",
        "175 specifieke beveiligingstests",
    ],
    "test_title": "Testdekking",
    "test_bullets": [
        "6.300+ tests verdeeld over 170+ testbestanden",
        "RAGAS-evaluatiepijplijn voor antwoordkwaliteitsscore",
        "MRR (Mean Reciprocal Rank) evaluatie voor geheugenophaling",
        "Pre-fase certificeringscontroles v\u00f3\u00f3r grote updates",
    ],
    "commercial_title": "Commerci\u00eble Mogelijkheden",
    "commercial_sections": [
        ("Direct-to-consumer product",
         "Verpak en verkoop als eenmalige aankoop of abonnement voor Belgische/Benelux-huishoudens. "
         "De ouderenzorg, medicatietracking en Bewakingsmodus maken het bijzonder aantrekkelijk voor "
         "families met ouder wordende ouders."),
        ("White-label voor integratoren",
         "De modulaire agentarchitectuur en het schone skill-pluginsysteem maken Anora eenvoudig te "
         "hermerken en uit te breiden. Smart home-installateurs, telecomoperatoren of zorgbedrijven "
         "kunnen het inbedden als een private-label product."),
        ("B2B: MKB-netwerkbeveiliging",
         "De netwerkbeveiligingsstack (DNS-filtering, DDoS-detectie, firewallbeheer, apparaatregister) "
         "is een complete oplossing die veel kleine bedrijven missen. Deze module alleen al heeft "
         "zelfstandige commerci\u00eble waarde."),
        ("Platform / API-bedrijf",
         "De HTTP/HTTPS-serverlaag betekent dat Anora als API kan worden aangeboden. Apps van derden "
         "kunnen het geheugen bevragen, automatiseringen activeren of de Belgische kennisbank als "
         "dienst gebruiken."),
        ("Onderzoek / trainingsdata",
         "De drietalige Belgische kennisbank (42 onderwerpen, 51 trefwoordkoppelingen, 16 offici\u00eble "
         "portaallinks) en de RAGAS-evaluatiepijplijn hebben waarde voor NLP-onderzoek gericht op "
         "Benelux-talen."),
    ],
    "included_title": "Wat Is Inbegrepen in de Verkoop",
    "included_bullets": [
        "Volledige Python-broncode \u2014 alle modules, agenten, vaardigheden en tests",
        "Electron desktop-applicatiebron",
        "Android-app \u2014 voorgebouwde ondertekende APK (Anora.apk) + volledige Android Studio-bron",
        "Volledige documentatieset (EN/NL/FR handleidingen, woordenlijsten, architectuurdocumenten, herstelrunbooks)",
        "Seeddata: Belgische kennisbank (SQLite), oplichtingspatronen, noodprotocollen, DNS-blokkeerlijsten (5,9M+ domeinen)",
        "Evaluatiepijplijn (RAGAS + MRR-scripts)",
        "Ontwikkelingsroadmap (BRAINSTORM-STAGED-PLAN.txt) \u2014 gepland Stadium F omvat camera's, sensoren en energiebeheer",
        "Voorgeconfigureerde .venv (Python 3.12.10)",
    ],
    "included_note": (
        "Opmerking: Ollama en LLM-modelgewichten zijn niet gebundeld (open-source, gratis downloadbaar). "
        "Een Home Assistant-instantie is vereist voor volledige smart home-functionaliteit."
    ),
    "android_title": "Android-App \u2014 Inbegrepen",
    "android_intro": (
        "Een native Android-begeleidingsapp is inbegrepen in de verkoop. De APK is voorgebouwd en klaar "
        "om te installeren \u2014 geen app store vereist."
    ),
    "android_what_title": "Wat de app doet",
    "android_what_bullets": [
        "Verbindt met de Anora PC-server via uw lokale Wi-Fi / LAN",
        "PIN-geauthenticeerd \u2014 gebruikt dezelfde remote_pin als de PC-server",
        "Volledige chatinterface \u2014 stuur opdrachten en ontvang antwoorden vanuit elke kamer",
        "HTTPS-ondersteuning \u2014 werkt met het zelfondertekende TLS-certificaat gebundeld in de APK",
        "Dagelijkse achtergrondsynchronisatie via Android WorkManager \u2014 houdt taal en configuratie automatisch gesynchroniseerd (eenmaal per 24u op Wi-Fi)",
        "Handmatige synchronisatie op elk moment beschikbaar via Instellingen",
    ],
    "android_tech_title": "Technische details",
    "android_tech_bullets": [
        "Minimale Android-versie: 8.0 (API 26) \u2014 dekt de overgrote meerderheid van actieve Android-apparaten",
        "Compatibel met Xiaomi (MIUI / HyperOS), Samsung, OnePlus en standaard Android",
        "Ondertekende APK klaar voor sideloading \u2014 geen ontwikkelaarsmodus of USB-debugging nodig",
        "Gebouwd met Android Studio, Gradle, JDK 17, Android SDK \u2014 volledige bron inbegrepen",
        "Certificaat is ingebed in de APK \u2014 als het servercertificaat wordt vernieuwd, is een eenvoudige APK-herbouw alles wat nodig is",
    ],
    "android_install_title": "Installatie",
    "android_install_text": (
        "Zet Anora.apk over naar de telefoon (USB, Telegram, e-mail of Google Drive), tik om te installeren, "
        "sta onbekende bronnen toe wanneer gevraagd, voer het server-IP, de poort (8787) en de PIN in \u2014 klaar. "
        "Geen technische expertise vereist voor de eindgebruiker."
    ),
    "gaps_title": "Bekende Hiaten & Volgende Stappen",
    "gaps_intro": "Anora is productierijp voor persoonlijk gebruik. Voor commerci\u00eble uitrol op schaal moet een koper overwegen:",
    "gaps_bullets": [
        "Stadium F (gepland, nog niet gebouwd): camerafeeds, fysieke sensoren, energiedashboard",
        "Cloud-synchronisatieoptie: momenteel 100% lokaal \u2014 een koper die een SaaS-model nastreeft, moet een synchronisatielaag toevoegen",
        "iOS-app: Android is klaar; een iOS-begeleidingsapp is nog niet gebouwd",
        "KYC/onboarding-flow: gebruikersinstelling vereist handmatige configuratiewijzigingen; een gepolijste eerste-keer-wizard zou de out-of-box-ervaring verbeteren",
        "Verpakking: nog geen installatieprogramma of .exe-bundel \u2014 vereist momenteel PowerShell-lancering",
    ],
    "dev_effort_title": "Vertegenwoordigde Ontwikkelingsinspanning",
    "dev_stats": [
        ("7", "Voltooide fasen"), ("4", "Stabilisatiefasen"), ("19", "Verhardingsstappen"),
        ("170+", "Testbestanden"), ("31", "Vaardigheidsmodules"),
    ],
    "dev_effort_text": (
        "Het project omvat smart home-automatisering, netwerkbeveiliging, AI-agentarchitectuur, ouderenzorg, "
        "gezondheidsmonitoring, privacy-engineering, Belgische compliance-kennis, meertalige NLP en zelflerende "
        "AI \u2014 domeinen die normaal meerdere gespecialiseerde ontwikkelaars zouden vereisen om vanaf nul te bouwen."
    ),
    "contact_title": "Contact & Volgende Stappen",
    "contact_text1": (
        "Dit document wordt in vertrouwen verstrekt aan potenti\u00eble kopers. Volledige codetoegang, een live "
        "demonstratie en technische Q&A zijn op verzoek beschikbaar onder NDA."
    ),
    "contact_text2": (
        "Om verder te gaan, antwoord alstublieft met uw gewenste contactmethode en eventuele specifieke vragen "
        "over de codebase, architectuur of commercieel potentieel."
    ),
    "footer": "Anora  \u2022  Vertrouwelijk Koperspakket  \u2022  Mei 2026",
}

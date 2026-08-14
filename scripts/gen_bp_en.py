"""English content for Anora Buyer Package."""

EN = {
    "title": "ANORA",
    "subtitle1": "Personal AI Assistant \u2014 Project Sale",
    "subtitle2": "Confidential Buyer Information Package  |  May 2026",
    "stats": [
        ("195+", "Skills"), ("32", "Modules"), ("6,300+", "Tests"),
        ("12+", "AI Agents"), ("3+", "Platforms"),
    ],
    "tagline": "Production-ready  \u2022  Self-evolving  \u2022  Belgium-native  \u2022  Privacy-first  \u2022  Android app included",
    "exec_summary_title": "Executive Summary",
    "exec_summary": (
        "Anora is a fully self-hosted, privacy-first personal AI assistant built for the Belgian and Benelux market. "
        "It combines voice interaction, smart home automation, network security, elderly care, health tracking, and a "
        "multilingual knowledge base into a single, production-hardened platform."
    ),
    "exec_summary2": (
        "The system is written in Python (3.12), uses local LLMs via Ollama as its AI backbone, and stores all user "
        "data on-device \u2014 no cloud subscription required. With 195+ skills across 32 modules, 12 specialized AI "
        "agents, full trilingual support (EN/NL/FR), and a self-evolving engine that can fix its own bugs and build "
        "new skills, Anora represents a significant investment of engineering effort ready for immediate use or "
        "commercialization."
    ),
    "what_buying_title": "What You Are Buying",
    "what_buying_subtitle1": "A complete, working product \u2014 not a prototype",
    "what_buying_text1": (
        "Anora has completed 4 full stabilization phases (19 steps), 7 development stages, and 6,300+ automated "
        "tests. Every major module is functional, documented, and tested. This is not a proof-of-concept."
    ),
    "what_buying_subtitle2": "A rare niche: Belgium-native AI",
    "what_buying_text2": "Most AI assistants are US-centric. Anora was built specifically for Belgian daily life:",
    "what_buying_bullets2": [
        "Garbage collection schedules by gemeente",
        "On-call pharmacy lookup by postcode",
        "Belgian tax deadlines and government portal links",
        "Safeonweb.be scam alert integration (Centre for Cybersecurity Belgium)",
        "Trilingual: English, Dutch, French \u2014 auto-detects language",
    ],
    "what_buying_subtitle3": "Privacy and local AI \u2014 a growing market",
    "what_buying_text3": (
        "Anora runs entirely on local hardware. No user data leaves the device. All memory is encrypted at rest "
        "(Fernet), and the digital vault stores sensitive documents securely. This directly addresses growing "
        "consumer concern about cloud AI privacy."
    ),
    "features_title": "Full Feature Overview",
    "features_headers": ["Module", "Capabilities", "Status"],
    "features_rows": [
        ("Smart Home", "Home Assistant + MQTT, lights, thermostat, locks, routines, IF-THEN automation engine", "Complete"),
        ("Network Security", "ARP scan, DNS filter (5.9M+ domains), DDoS detection, firewall blocking, threat monitoring", "Complete"),
        ("Memory & Learning", "FAISS semantic memory, episodic + procedural memory, auto-learn, multilingual recall", "Complete"),
        ("Elderly Care", "Check-in schedules, medication tracking + escalation, fall detection, family hub", "Complete"),
        ("Health Tracking", "Vitals (BP, weight, glucose), appointment scheduling, trend analysis over 30 days", "Complete"),
        ("Emergency & Safety", "Gas/fire/intruder protocols, panic words, escalation to emergency contacts, Guardian Mode", "Complete"),
        ("Privacy & Vault", "Fernet encryption, digital vault, privacy audit, family emergency vault access", "Complete"),
        ("Scam Detection", "Phishing analysis, Safeonweb.be live alerts, Belgian scam cross-reference", "Complete"),
        ("Belgium Knowledge", "42 trilingual topics: admin, health, transport, housing, education, energy", "Complete"),
        ("Self-Evolving AI", "FAISS codebase index, auto bug-fix, skill builder, rollback on failure, fix history", "Complete"),
        ("Tasks & Reminders", "To-do lists, recurring reminders, macros (command chains)", "Complete"),
        ("Multi-User", "Per-user profiles, memory isolation, PIN auth, role-based permissions", "Complete"),
        ("Voice & TTS", "Wake word, TTS/STT, simplified mode, volume control", "Complete"),
        ("Web & Knowledge", "DDG + Wikipedia + web scrape, document Q&A (PDF/DOCX/XLSX), source attribution", "Complete"),
        ("Desktop App", "Electron-based GUI shell", "Complete"),
        ("WOL & Connectivity", "Wake-on-LAN, internet monitoring, UPS/power monitoring", "Complete"),
    ],
    "tech_title": "Technical Stack",
    "tech_core_title": "Core Technologies",
    "tech_core_bullets": [
        "Python 3.12 \u2014 primary language (stable .venv included)",
        "Ollama \u2014 local LLM runtime (llama3.1:8b default; llama3.2:3b for fast tasks)",
        "FAISS \u2014 vector memory (sentence-transformers embeddings, scales to millions of records)",
        "Home Assistant + MQTT \u2014 smart home integration",
        "SQLite \u2014 Belgian knowledge base",
        "Fernet (cryptography) \u2014 at-rest encryption for vault and sensitive data",
        "Electron \u2014 desktop GUI shell",
        "HTTPS/TLS \u2014 all API traffic, security headers, CORS locked down",
    ],
    "ai_arch_title": "AI Architecture",
    "ai_arch_text": (
        "Anora uses a multi-agent coordinator pattern. A central dispatcher routes each request to the appropriate "
        "specialized agent(s). Agents collaborate on complex queries (e.g. NetworkAgent + SafetyAgent for threat response)."
    ),
    "ai_arch_bullets": [
        "12+ domain agents: Smart Home, Network, Care, Health, Knowledge, Memory, Privacy, Profile, Safety, Conversation, Workflow, Automation",
        "LLM-based intent classifier routes queries to the right agent",
        "Confidence scoring with fallback chains \u2014 graceful degradation when AI is uncertain",
        "Self-correction loop: Anora detects when her own answers are weak and can retry",
    ],
    "security_title": "Security Hardening",
    "security_bullets": [
        "Prompt injection guard \u2014 blocks role-switch attacks, system prompt extraction, encoding bypasses",
        "Session guard \u2014 128-bit session IDs, replay detection, concurrent IP abuse protection",
        "Shell sanitizer \u2014 validates all OS-facing input (device names, IPs, MACs, paths)",
        "PIN via environment variable only \u2014 no plaintext secrets in config files",
        "175 dedicated security tests",
    ],
    "test_title": "Test Coverage",
    "test_bullets": [
        "6,300+ tests across 170+ test files",
        "RAGAS evaluation pipeline for answer quality scoring",
        "MRR (Mean Reciprocal Rank) evaluation for memory retrieval",
        "Pre-stage certification checks before major updates",
    ],
    "commercial_title": "Commercial Opportunities",
    "commercial_sections": [
        ("Direct-to-consumer product",
         "Package and sell as a one-time purchase or subscription for Belgian/Benelux households. The elderly care, "
         "medication tracking, and Guardian Mode features make it particularly compelling for families with aging parents."),
        ("White-label for integrators",
         "The modular agent architecture and clean skill plugin system make Anora straightforward to rebrand and extend. "
         "Smart home installers, telecom operators, or healthcare companies could embed it as a private-label product."),
        ("B2B: SME network security",
         "The network security stack (DNS filtering, DDoS detection, firewall management, device registry) is a complete "
         "solution that many small businesses lack. This module alone has standalone commercial value."),
        ("Platform / API business",
         "The HTTP/HTTPS server layer means Anora can be exposed as an API. Third-party apps could query its memory, "
         "trigger automations, or use its Belgium knowledge base as a service."),
        ("Research / training data",
         "The trilingual Belgian knowledge base (42 topics, 51 keyword mappings, 16 official portal links) and the RAGAS "
         "evaluation pipeline have value for NLP research targeting Benelux languages."),
    ],
    "included_title": "What Is Included in the Sale",
    "included_bullets": [
        "Complete Python source code \u2014 all modules, agents, skills, and tests",
        "Electron desktop application source",
        "Android app \u2014 pre-built signed APK (Anora.apk) + full Android Studio source",
        "Full documentation set (EN/NL/FR how-to guides, vocabulary references, architecture docs, recovery runbooks)",
        "Seed data: Belgian knowledge base (SQLite), scam patterns, emergency protocols, DNS blocklists (5.9M+ domains)",
        "Evaluation pipeline (RAGAS + MRR scripts)",
        "Development roadmap (BRAINSTORM-STAGED-PLAN.txt) \u2014 planned Stage F covers cameras, sensors, and energy management",
        "Pre-configured .venv (Python 3.12.10)",
    ],
    "included_note": (
        "Note: Ollama and LLM model weights are not bundled (open-source, freely downloadable). A Home Assistant "
        "instance is required for full smart home functionality."
    ),
    "android_title": "Android App \u2014 Included",
    "android_intro": (
        "A native Android companion app is included in the sale. The APK is pre-built and ready to install \u2014 "
        "no app store required."
    ),
    "android_what_title": "What the app does",
    "android_what_bullets": [
        "Connects to the Anora PC server over your local Wi-Fi / LAN",
        "PIN-authenticated \u2014 uses the same remote_pin as the PC server",
        "Full chat interface \u2014 send commands and receive responses from any room",
        "HTTPS support \u2014 works with the self-signed TLS certificate bundled in the APK",
        "Daily background sync via Android WorkManager \u2014 keeps language and config in sync automatically (once per 24h on Wi-Fi)",
        "Manual sync available any time from Settings",
    ],
    "android_tech_title": "Technical details",
    "android_tech_bullets": [
        "Minimum Android version: 8.0 (API 26) \u2014 covers the vast majority of active Android devices",
        "Compatible with Xiaomi (MIUI / HyperOS), Samsung, OnePlus, and standard Android",
        "Signed APK ready for sideloading \u2014 no developer mode or USB debugging needed",
        "Built with Android Studio, Gradle, JDK 17, Android SDK \u2014 full source included",
        "Certificate is embedded in the APK \u2014 if the server cert is regenerated, a simple APK rebuild is all that's needed",
    ],
    "android_install_title": "Installation",
    "android_install_text": (
        "Transfer Anora.apk to the phone (USB, Telegram, email, or Google Drive), tap to install, allow unknown "
        "sources when prompted, enter the server IP, port (8787), and PIN \u2014 done. No technical expertise "
        "required for the end user."
    ),
    "gaps_title": "Known Gaps & Next Steps",
    "gaps_intro": "Anora is production-ready for personal use. For commercial deployment at scale, a buyer should consider:",
    "gaps_bullets": [
        "Stage F (planned, not yet built): camera feeds, physical sensors, energy dashboard",
        "Cloud sync option: currently 100% local \u2014 a buyer targeting a SaaS model would need to add a sync layer",
        "iOS app: Android is done; an iOS companion app is not yet built",
        "KYC/onboarding flow: user setup requires manual config edits; a polished first-run wizard would improve out-of-box experience",
        "Packaging: no installer or .exe bundle yet \u2014 currently requires PowerShell launch",
    ],
    "dev_effort_title": "Development Effort Represented",
    "dev_stats": [
        ("7", "Completed stages"), ("4", "Stabilization phases"), ("19", "Hardening steps"),
        ("170+", "Test files"), ("31", "Skill modules"),
    ],
    "dev_effort_text": (
        "The project spans smart home automation, network security, AI agent architecture, elderly care, health "
        "tracking, privacy engineering, Belgian compliance knowledge, multilingual NLP, and self-evolving AI \u2014 "
        "domains that would typically require multiple specialized developers to build from scratch."
    ),
    "contact_title": "Contact & Next Steps",
    "contact_text1": (
        "This document is provided in confidence to prospective buyers. Full code access, a live demonstration, "
        "and technical Q&A are available upon request under NDA."
    ),
    "contact_text2": (
        "To proceed, please respond with your preferred contact method and any specific questions about the "
        "codebase, architecture, or commercial potential."
    ),
    "footer": "Anora  \u2022  Confidential Buyer Package  \u2022  May 2026",
}

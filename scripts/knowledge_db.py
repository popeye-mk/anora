"""
Knowledge database helper for Jarvis topics.

Features combined into one script:
1) Topic storage
2) Context and drill-down follow-up questions ("tell me more")
3) Multi-step procedures
4) Related topic suggestions
5) NLU keyword coverage + regional differentiation

Usage examples:
  python scripts/knowledge_db.py init
  python scripts/knowledge_db.py seed
  python scripts/knowledge_db.py list-topics --region BE --lang en
  python scripts/knowledge_db.py suggest --query "doctor appointment mutuality"
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path
from typing import Iterable

# Allow importing from project root
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = WORKSPACE_ROOT / "data" / "knowledge_base.db"


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS topics (
            topic_id INTEGER PRIMARY KEY AUTOINCREMENT,
            slug TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            category TEXT DEFAULT 'General',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS topic_regions (
            topic_id INTEGER NOT NULL,
            region_code TEXT NOT NULL,
            PRIMARY KEY (topic_id, region_code),
            FOREIGN KEY (topic_id) REFERENCES topics(topic_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS topic_languages (
            topic_id INTEGER NOT NULL,
            language_code TEXT NOT NULL,
            PRIMARY KEY (topic_id, language_code),
            FOREIGN KEY (topic_id) REFERENCES topics(topic_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS topic_keywords (
            topic_id INTEGER NOT NULL,
            keyword TEXT NOT NULL,
            PRIMARY KEY (topic_id, keyword),
            FOREIGN KEY (topic_id) REFERENCES topics(topic_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS follow_up_questions (
            followup_id INTEGER PRIMARY KEY AUTOINCREMENT,
            topic_id INTEGER NOT NULL,
            question TEXT NOT NULL,
            answer TEXT NOT NULL,
            display_order INTEGER DEFAULT 1,
            FOREIGN KEY (topic_id) REFERENCES topics(topic_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS procedure_steps (
            step_id INTEGER PRIMARY KEY AUTOINCREMENT,
            topic_id INTEGER NOT NULL,
            step_number INTEGER NOT NULL,
            title TEXT NOT NULL,
            details TEXT NOT NULL,
            UNIQUE(topic_id, step_number),
            FOREIGN KEY (topic_id) REFERENCES topics(topic_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS related_topics (
            source_topic_id INTEGER NOT NULL,
            target_topic_id INTEGER NOT NULL,
            note TEXT,
            PRIMARY KEY (source_topic_id, target_topic_id),
            FOREIGN KEY (source_topic_id) REFERENCES topics(topic_id) ON DELETE CASCADE,
            FOREIGN KEY (target_topic_id) REFERENCES topics(topic_id) ON DELETE CASCADE,
            CHECK (source_topic_id != target_topic_id)
        );

        CREATE INDEX IF NOT EXISTS idx_topics_slug ON topics(slug);
        CREATE INDEX IF NOT EXISTS idx_keywords_keyword ON topic_keywords(keyword);
        CREATE INDEX IF NOT EXISTS idx_followups_topic ON follow_up_questions(topic_id);
        CREATE INDEX IF NOT EXISTS idx_steps_topic ON procedure_steps(topic_id);
        """
    )
    conn.commit()


def _insert_many(
    conn: sqlite3.Connection,
    query: str,
    rows: Iterable[tuple],
) -> None:
    conn.executemany(query, list(rows))


def add_topic(
    conn: sqlite3.Connection,
    slug: str,
    title: str,
    content: str,
    category: str,
    regions: list[str],
    languages: list[str],
    keywords: list[str],
) -> int:
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO topics (slug, title, content, category)
        VALUES (?, ?, ?, ?)
        """,
        (slug, title, content, category),
    )
    topic_id = cur.lastrowid

    _insert_many(
        conn,
        "INSERT INTO topic_regions (topic_id, region_code) VALUES (?, ?)",
        ((topic_id, r.strip().upper()) for r in regions if r.strip()),
    )
    _insert_many(
        conn,
        "INSERT INTO topic_languages (topic_id, language_code) VALUES (?, ?)",
        ((topic_id, l.strip().lower()) for l in languages if l.strip()),
    )
    _insert_many(
        conn,
        "INSERT INTO topic_keywords (topic_id, keyword) VALUES (?, ?)",
        ((topic_id, k.strip().lower()) for k in keywords if k.strip()),
    )

    conn.commit()
    return topic_id


def get_topic_id(conn: sqlite3.Connection, slug: str) -> int | None:
    row = conn.execute("SELECT topic_id FROM topics WHERE slug = ?", (slug,)).fetchone()
    return int(row["topic_id"]) if row else None


def add_follow_up(
    conn: sqlite3.Connection,
    topic_slug: str,
    question: str,
    answer: str,
    display_order: int,
) -> None:
    topic_id = get_topic_id(conn, topic_slug)
    if topic_id is None:
        raise ValueError(f"Topic not found: {topic_slug}")

    conn.execute(
        """
        INSERT INTO follow_up_questions (topic_id, question, answer, display_order)
        VALUES (?, ?, ?, ?)
        """,
        (topic_id, question, answer, display_order),
    )
    conn.commit()


def add_step(
    conn: sqlite3.Connection,
    topic_slug: str,
    step_number: int,
    title: str,
    details: str,
) -> None:
    topic_id = get_topic_id(conn, topic_slug)
    if topic_id is None:
        raise ValueError(f"Topic not found: {topic_slug}")

    conn.execute(
        """
        INSERT INTO procedure_steps (topic_id, step_number, title, details)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(topic_id, step_number)
        DO UPDATE SET title=excluded.title, details=excluded.details
        """,
        (topic_id, step_number, title, details),
    )
    conn.commit()


def link_related(
    conn: sqlite3.Connection,
    source_slug: str,
    target_slug: str,
    note: str = "",
    bidirectional: bool = True,
) -> None:
    source_id = get_topic_id(conn, source_slug)
    target_id = get_topic_id(conn, target_slug)
    if source_id is None:
        raise ValueError(f"Topic not found: {source_slug}")
    if target_id is None:
        raise ValueError(f"Topic not found: {target_slug}")

    conn.execute(
        """
        INSERT OR IGNORE INTO related_topics (source_topic_id, target_topic_id, note)
        VALUES (?, ?, ?)
        """,
        (source_id, target_id, note),
    )
    if bidirectional:
        conn.execute(
            """
            INSERT OR IGNORE INTO related_topics (source_topic_id, target_topic_id, note)
            VALUES (?, ?, ?)
            """,
            (target_id, source_id, note),
        )
    conn.commit()


def list_topics(conn: sqlite3.Connection, region: str | None, lang: str | None) -> list[sqlite3.Row]:
    params: list[str] = []
    query = """
        SELECT DISTINCT t.topic_id, t.slug, t.title, t.category
        FROM topics t
        LEFT JOIN topic_regions tr ON tr.topic_id = t.topic_id
        LEFT JOIN topic_languages tl ON tl.topic_id = t.topic_id
        WHERE 1=1
    """
    if region:
        query += " AND tr.region_code = ?"
        params.append(region.upper())
    if lang:
        query += " AND tl.language_code = ?"
        params.append(lang.lower())
    query += " ORDER BY t.title"

    return conn.execute(query, params).fetchall()


def suggest_topics(conn: sqlite3.Connection, query_text: str, limit: int = 5) -> list[sqlite3.Row]:
    terms = [t.strip().lower() for t in query_text.split() if t.strip()]
    if not terms:
        return []

    placeholders = ",".join("?" for _ in terms)
    query = f"""
        SELECT t.slug, t.title, COUNT(*) AS score
        FROM topic_keywords k
        JOIN topics t ON t.topic_id = k.topic_id
        WHERE k.keyword IN ({placeholders})
        GROUP BY t.topic_id, t.slug, t.title
        ORDER BY score DESC, t.title ASC
        LIMIT ?
    """
    rows = conn.execute(query, [*terms, limit]).fetchall()
    return rows


def show_topic(conn: sqlite3.Connection, topic_slug: str) -> dict[str, list[sqlite3.Row] | sqlite3.Row | None]:
    topic = conn.execute(
        "SELECT topic_id, slug, title, content, category FROM topics WHERE slug = ?",
        (topic_slug,),
    ).fetchone()
    if topic is None:
        return {"topic": None, "followups": [], "steps": [], "related": []}

    topic_id = int(topic["topic_id"])
    followups = conn.execute(
        """
        SELECT question, answer, display_order
        FROM follow_up_questions
        WHERE topic_id = ?
        ORDER BY display_order, followup_id
        """,
        (topic_id,),
    ).fetchall()
    steps = conn.execute(
        """
        SELECT step_number, title, details
        FROM procedure_steps
        WHERE topic_id = ?
        ORDER BY step_number
        """,
        (topic_id,),
    ).fetchall()
    related = conn.execute(
        """
        SELECT t.slug, t.title, r.note
        FROM related_topics r
        JOIN topics t ON t.topic_id = r.target_topic_id
        WHERE r.source_topic_id = ?
        ORDER BY t.title
        """,
        (topic_id,),
    ).fetchall()

    return {
        "topic": topic,
        "followups": followups,
        "steps": steps,
        "related": related,
    }


def seed(conn: sqlite3.Connection) -> None:
    # Minimal seed set to match the existing Jarvis Belgium-focused topics.
    seeds = [
        {
            "slug": "doctor-appointments",
            "title": "Doctor Appointments",
            "content": "How to book, confirm, and prepare for GP and specialist appointments in Belgium.",
            "category": "Health",
            "regions": ["BE"],
            "languages": ["en", "nl", "fr"],
            "keywords": [
                "doctor",
                "gp",
                "huisarts",
                "medecin",
                "appointment",
                "afspraak",
                "rendez-vous",
                "mutuality",
                "mutualiteit",
                "mutualite",
            ],
            "followups": [
                (
                    "Tell me more about required documents",
                    "Bring eID/itsme, mutuality card, referral if needed, and current medication list.",
                    1,
                ),
                (
                    "How do I reschedule?",
                    "Use the clinic portal or call during office hours; cancel early to avoid no-show penalties.",
                    2,
                ),
            ],
            "steps": [
                (1, "Choose provider", "Find a GP/specialist via insurer portal or local recommendations."),
                (2, "Book slot", "Book online or by phone and confirm date, time, and address."),
                (3, "Prepare visit", "Collect documents and write key symptoms/questions."),
            ],
        },
        {
            "slug": "taxes",
            "title": "Taxes",
            "content": "Belgian tax filing overview including Tax-on-web and common declarations.",
            "category": "Finance",
            "regions": ["BE"],
            "languages": ["en", "nl", "fr"],
            "keywords": ["tax", "belasting", "impot", "aangifte", "declaration", "myminfin", "tax-on-web"],
            "followups": [
                (
                    "Tell me more about deadlines",
                    "Check annual FPS Finance deadlines for online and paper submissions.",
                    1,
                )
            ],
            "steps": [
                (1, "Collect tax forms", "Gather salary, benefits, and deductible expense documents."),
                (2, "Open Tax-on-web", "Authenticate with eID/itsme and review prefilled details."),
                (3, "Submit", "Validate, submit, and save your filing proof."),
            ],
        },
    ]

    for item in seeds:
        existing_id = get_topic_id(conn, item["slug"])
        if existing_id is None:
            add_topic(
                conn,
                slug=item["slug"],
                title=item["title"],
                content=item["content"],
                category=item["category"],
                regions=item["regions"],
                languages=item["languages"],
                keywords=item["keywords"],
            )

        for q, a, order in item["followups"]:
            add_follow_up(conn, item["slug"], q, a, order)

        for number, title, details in item["steps"]:
            add_step(conn, item["slug"], number, title, details)

    link_related(conn, "doctor-appointments", "taxes", "Useful when residency/insurance status affects paperwork.")


# ---------------------------------------------------------------------------
# Category mapping for the 42 Belgium KB topics
# ---------------------------------------------------------------------------

_TOPIC_CATEGORIES: dict[str, str] = {
    "municipality": "Administration",
    "address registration": "Administration",
    "eid": "Administration",
    "public services portal": "Administration",
    "digital services": "Administration",
    "healthcare": "Health",
    "mutuality": "Health",
    "pharmacy": "Health",
    "need a doctor": "Health",
    "taxes": "Finance",
    "tax on web": "Finance",
    "bank account": "Finance",
    "insurance": "Finance",
    "pension": "Finance",
    "housing": "Housing",
    "utilities": "Housing",
    "rental contract": "Housing",
    "tenant rights": "Housing",
    "employment": "Employment",
    "vdab": "Employment",
    "actiris": "Employment",
    "forem": "Employment",
    "work permit": "Employment",
    "self employed": "Employment",
    "new job": "Employment",
    "immigration": "Immigration",
    "immigration office": "Immigration",
    "residence permit": "Immigration",
    "just moved": "Immigration",
    "new in belgium": "Immigration",
    "transport": "Transport",
    "driving license": "Transport",
    "education": "Education",
    "childcare": "Education",
    "social security": "Social",
    "child benefit": "Social",
    "marriage": "Social",
    "voting": "Social",
    "public holidays": "Social",
    "consumer rights": "Social",
    "emergency": "Safety",
    "waste recycling": "Environment",
}

# ---------------------------------------------------------------------------
# Follow-up Q&A per topic  (question, answer, display_order)
# ---------------------------------------------------------------------------

_TOPIC_FOLLOWUPS: dict[str, list[tuple[str, str, int]]] = {
    "municipality": [
        ("What documents do I need?", "Bring a valid ID (passport or eID) and proof of your new address such as a rental contract.", 1),
        ("How long does registration take?", "Registration is usually processed within a few days, but a community officer may visit to verify your address within 8 working days.", 2),
    ],
    "address registration": [
        ("What is the deadline for registering?", "You must register within 8 days of moving to a new address in Belgium.", 1),
        ("Can I register online?", "Some municipalities offer online pre-registration, but you generally need to visit the town hall in person.", 2),
    ],
    "eid": [
        ("How do I activate my eID?", "Use the eID software from eid.belgium.be and a card reader. Follow the on-screen activation steps.", 1),
        ("What if I lose my eID?", "Report the loss immediately to your municipality and to Doc Stop (tel. 00800 2123 2123) to block the certificates.", 2),
    ],
    "healthcare": [
        ("How do I get reimbursed?", "After a medical visit, submit your receipt (getuigschrift/attestation) to your mutuality for partial reimbursement.", 1),
        ("What about emergency care?", "Call 112 for emergencies. Emergency room costs are higher but are also partially reimbursed by your mutuality.", 2),
    ],
    "mutuality": [
        ("Which mutuality should I choose?", "Major ones include CM/MC, Solidaris, Helan, Partenamut, and the neutral HZIV/CAAMI. Compare supplementary benefits.", 1),
        ("Is mutuality membership mandatory?", "Yes, all Belgian residents must be affiliated with a mutuality or the auxiliary fund (HZIV/CAAMI).", 2),
    ],
    "pharmacy": [
        ("How do I find a pharmacy on duty?", "Call 0903 99 000 or check pharmacie.be / apotheek.be for night and weekend duty pharmacies.", 1),
        ("Can I get medicine without a prescription?", "Some over-the-counter medications are available, but many require a doctor's prescription.", 2),
    ],
    "taxes": [
        ("What is the deadline for filing?", "Online filing via Tax-on-web is usually due end of June; paper filing earlier. Check myminfin.be for exact dates.", 1),
        ("Do I need an accountant?", "For straightforward employee declarations, Tax-on-web pre-fills most data. Self-employed or complex cases benefit from an accountant.", 2),
    ],
    "tax on web": [
        ("How do I log in?", "Log in at myminfin.be using your eID with a card reader, or via the itsme app.", 1),
        ("What if the pre-filled data is wrong?", "You can modify pre-filled fields directly. Keep supporting documents in case of a later audit.", 2),
    ],
    "bank account": [
        ("Which documents do I need?", "Typically your eID or passport and proof of Belgian address. Some banks also ask for proof of income.", 1),
        ("Can I open an account online?", "Several banks allow online account opening with itsme verification, but some require an in-branch visit.", 2),
    ],
    "housing": [
        ("What is the typical deposit?", "A rental deposit (huurwaarborg/garantie locative) is usually 2-3 months' rent, held in a blocked bank account.", 1),
        ("Do I need to register the lease?", "Yes, rental contracts must be registered with the regional authorities. Your landlord is typically responsible.", 2),
    ],
    "utilities": [
        ("How do I compare energy prices?", "Use the CREG comparison tool (creg.be) to compare electricity and gas offers from different providers.", 1),
        ("What happens when I move?", "Notify your current providers and either transfer your contracts or close them and open new ones at the new address.", 2),
    ],
    "employment": [
        ("How do I register as a job seeker?", "Register with your regional service: VDAB (Flanders), Actiris (Brussels), or Forem (Wallonia).", 1),
        ("Am I entitled to unemployment benefits?", "If you've worked enough qualifying days, apply through your union or the auxiliary fund (HVW/CAPAC).", 2),
    ],
    "transport": [
        ("How do I buy a train pass?", "Purchase at NMBS/SNCB stations, via the app, or online at belgiantrain.be. Railcards offer discounts.", 1),
        ("Is there a single ticket for all networks?", "No single national ticket exists, but MOBIB cards work across STIB, De Lijn, and TEC within their zones.", 2),
    ],
    "emergency": [
        ("When should I call 112 vs 101?", "Call 112 for life-threatening emergencies (fire, medical, accident). Call 101 for non-urgent police matters.", 1),
        ("Is there a poison control center?", "Yes, call the Antigifcentrum / Centre Antipoisons at 070 245 245, available 24/7.", 2),
    ],
    "education": [
        ("How do I enroll my child?", "Contact the school directly or the local municipality. Enrollment periods vary by community and school level.", 1),
        ("Are there international schools?", "Yes, particularly in Brussels and Antwerp. They follow international curricula (IB, British, etc.).", 2),
    ],
    "immigration": [
        ("How long does a residence permit take?", "Processing times vary: EU citizens get a registration certificate within weeks; non-EU applications can take months.", 1),
        ("Do I need to learn a language?", "Flanders requires an integration course (inburgering) including Dutch classes for most non-EU newcomers.", 2),
    ],
    "just moved": [
        ("What should I do first?", "Register at your municipality within 8 days, then arrange utilities and notify your bank and employer.", 1),
        ("Do I need to update my car registration?", "If you moved within Belgium, update your address with the DIV (vehicle registration service).", 2),
    ],
    "new in belgium": [
        ("What is the integration course?", "In Flanders, inburgering includes Dutch classes, social orientation, and career guidance. Brussels and Wallonia have similar programs.", 1),
        ("How do I get a Belgian phone number?", "Buy a SIM card from providers like Proximus, Orange, or Telenet/BASE. A Belgian address may be required for a contract plan.", 2),
    ],
    "new job": [
        ("What documents does my employer need?", "Your eID or residence permit, bank account number, and social security number (NISS/INSZ).", 1),
        ("How are social contributions calculated?", "Approximately 13.07% is deducted from your gross salary; your employer pays an additional ~25% on top.", 2),
    ],
    "need a doctor": [
        ("How do I find a GP near me?", "Use the 1733 helpline or search on doctoranytime.be, rfrnt.be, or your mutuality's provider directory.", 1),
        ("What does a consultation cost?", "A standard GP visit costs around €25-30. Your mutuality reimburses most of this; the rest is your personal share (remgeld/ticket modérateur).", 2),
    ],
    "vdab": [
        ("Do I have to register with VDAB?", "Yes, if you live in Flanders and are seeking work or receiving unemployment benefits, registration is mandatory.", 1),
        ("What training does VDAB offer?", "VDAB offers free vocational training, language courses, and career coaching for registered job seekers.", 2),
    ],
    "actiris": [
        ("What services does Actiris provide?", "Job listings, career guidance, training referrals, and support programs for Brussels job seekers.", 1),
        ("Can I register if I already have a job?", "Yes, Actiris also supports employed people looking for career changes or additional training.", 2),
    ],
    "forem": [
        ("What training is available through Forem?", "Forem offers professional training, language courses, and competency validation for Wallonia residents.", 1),
    ],
    "child benefit": [
        ("How do I apply?", "Apply through your regional family allowance fund after birth registration. In Flanders, contact a Groeipakket fund.", 1),
        ("How much do I receive?", "Amounts vary by region, child's age, and family situation. Check the regional calculator for exact figures.", 2),
    ],
    "work permit": [
        ("Do EU citizens need a work permit?", "No, EU/EEA citizens have free movement and do not need a work permit in Belgium.", 1),
        ("What is the single permit?", "The single permit (combined permit) merges the work and residence permit into one application for non-EU workers.", 2),
    ],
    "immigration office": [
        ("How do I check my application status?", "Use the online tracking tool on dofi.ibz.be or contact your municipality for updates.", 1),
    ],
    "public services portal": [
        ("What can I do on the portal?", "Access tax info, social security statements, eBox messages, and manage your citizen profile.", 1),
        ("What is CSAM?", "CSAM is the federal authentication service that lets you log in to government portals using eID or itsme.", 2),
    ],
    "residence permit": [
        ("What types of residence permits exist?", "Types include EU registration, limited stay (A card), unlimited stay (B card), and long-term resident (C/D cards).", 1),
    ],
    "rental contract": [
        ("What should a contract include?", "Identity of parties, property description, rent amount, deposit, duration, and maintenance responsibilities.", 1),
        ("Can my landlord increase the rent?", "Rent indexation is allowed annually based on the health index. Other increases require contract renegotiation.", 2),
    ],
    "tenant rights": [
        ("Can my landlord enter without permission?", "No, the landlord must give reasonable notice and have your consent except in emergencies.", 1),
        ("What if repairs are not done?", "Send a formal written request. If unresolved, contact the regional housing inspection or a justice of the peace.", 2),
    ],
    "driving license": [
        ("Can I use my foreign license?", "EU licenses are valid. Non-EU licenses can be used temporarily; check your municipality for exchange requirements.", 1),
        ("What are the exam steps?", "Pass the theory exam, then choose between a driving school or provisional license to practice before the practical exam.", 2),
    ],
    "social security": [
        ("What is my NISS/INSZ number?", "Your national register number (rijksregisternummer) is printed on your eID. It serves as your social security identifier.", 1),
        ("What does social security cover?", "Healthcare, pensions, unemployment benefits, family allowances, work accident insurance, and occupational disease coverage.", 2),
    ],
    "pension": [
        ("How do I check my pension rights?", "Log in to mypension.be with your eID or itsme to see your accrued pension and estimated retirement amount.", 1),
        ("What is the retirement age?", "The statutory retirement age is gradually increasing to 66 (2025) and 67 (2030). Early retirement has conditions.", 2),
    ],
    "waste recycling": [
        ("What goes in the PMD bag?", "Plastic bottles and flasks, metal packaging, and drink cartons. Since 2023, the new blue bag also accepts all plastic packaging.", 1),
        ("Where do I bring bulky waste?", "Take large items to your municipal recycling park (containerpark). Some municipalities also offer periodic curbside collection.", 2),
    ],
    "insurance": [
        ("Is home insurance mandatory?", "Fire insurance (brandverzekering) is legally required for renters in Flanders and Wallonia. Owners are strongly advised.", 1),
        ("What is familiale insurance?", "Civil liability insurance (familiale) covers personal liability for accidental damage to third parties. Highly recommended.", 2),
    ],
    "marriage": [
        ("What documents do I need?", "Birth certificates, proof of identity and residence, and proof of civil status. Foreign nationals may need apostilled documents.", 1),
        ("How far in advance must I declare?", "You must declare the intention to marry at your municipality at least 14 days before the ceremony.", 2),
    ],
    "childcare": [
        ("How early should I register?", "Register as soon as possible, ideally during pregnancy. Waiting lists for licensed daycare can be long.", 1),
        ("Is childcare tax-deductible?", "Yes, childcare costs for children under 14 are partially tax-deductible on your annual tax return.", 2),
    ],
    "voting": [
        ("What happens if I don't vote?", "Voting is compulsory. Non-voters may receive a fine and, after repeated absences, lose the right to vote for 10 years.", 1),
        ("Can EU citizens vote?", "EU citizens can vote in municipal and European elections after registering at their municipality.", 2),
    ],
    "public holidays": [
        ("Do I get paid for public holidays?", "Yes, employees are entitled to paid leave on all 10 official public holidays. If you work, you get compensatory leave.", 1),
        ("What if a holiday falls on a weekend?", "Replacement days are negotiated per sector or company. Check your collective labour agreement.", 2),
    ],
    "self employed": [
        ("How much are social contributions?", "Quarterly contributions are roughly 20.5% of net professional income, with minimum and maximum thresholds.", 1),
        ("Do I need a VAT number?", "Yes, self-employed persons must register for VAT at the KBO/BCE and charge VAT on invoices.", 2),
    ],
    "consumer rights": [
        ("How do I return an online purchase?", "You have 14 days from delivery to withdraw from an online purchase without giving a reason (EU right of withdrawal).", 1),
        ("Where do I file a complaint?", "Contact the FPS Economy's Consumer Mediation Service or use the European ODR platform for cross-border disputes.", 2),
    ],
    "digital services": [
        ("What is itsme?", "itsme is a Belgian mobile app for digital identification and signing, linked to your eID. Accepted by banks and government.", 1),
        ("What is eBox?", "eBox is your digital mailbox for official government and employer documents, accessible via myebox.be.", 2),
    ],
}

# ---------------------------------------------------------------------------
# Procedure steps per topic  (step_number, title, details)
# ---------------------------------------------------------------------------

_TOPIC_STEPS: dict[str, list[tuple[int, str, str]]] = {
    "municipality": [
        (1, "Gather documents", "Collect your ID (passport or eID) and proof of address (rental contract, utility bill)."),
        (2, "Visit town hall", "Go to your local municipality office and request address registration."),
        (3, "Await verification", "A community officer may visit your address within 8 working days to confirm residency."),
    ],
    "address registration": [
        (1, "Prepare documents", "Bring your identity card and proof of residence such as a rental contract."),
        (2, "Visit municipality", "Go to the population desk at your local town hall within 8 days of moving."),
        (3, "Receive confirmation", "After verification, your address is updated in the National Register."),
    ],
    "eid": [
        (1, "Request at municipality", "Visit your local municipality to apply for a new or renewed eID. Bring a passport photo if required."),
        (2, "Collect your card", "Return to pick up your eID when notified (usually 2-3 weeks)."),
        (3, "Activate PIN codes", "Set your PIN codes at the municipality or activate online via eid.belgium.be."),
    ],
    "healthcare": [
        (1, "Join a mutuality", "Register with a health insurance fund (mutualité/ziekenfonds) for reimbursement coverage."),
        (2, "Find a GP", "Choose a general practitioner and register as a patient for continuity of care."),
        (3, "Submit receipts", "After each visit, submit your medical receipt to your mutuality for partial reimbursement."),
    ],
    "mutuality": [
        (1, "Choose a fund", "Compare CM, Solidaris, Helan, Partenamut, or neutral HZIV/CAAMI for supplementary benefits."),
        (2, "Register", "Sign up with your chosen mutuality by providing your eID and residence proof."),
        (3, "Receive membership card", "You'll get a mutuality card for use at doctors, pharmacies, and hospitals."),
    ],
    "taxes": [
        (1, "Collect documents", "Gather salary slips, expense receipts, and any tax forms from employers or banks."),
        (2, "Open Tax-on-web", "Log in at myminfin.be with eID or itsme. Review and correct pre-filled data."),
        (3, "Submit declaration", "Validate, submit, and save your filing confirmation."),
    ],
    "tax on web": [
        (1, "Authenticate", "Go to myminfin.be and log in with your eID card reader or itsme app."),
        (2, "Review pre-filled data", "Check employer-reported income and other pre-filled fields for accuracy."),
        (3, "Submit and save proof", "Submit your declaration and download/save the confirmation document."),
    ],
    "bank account": [
        (1, "Choose a bank", "Compare Belgian banks (BNP Paribas Fortis, KBC, ING, Belfius, etc.) for fees and services."),
        (2, "Visit branch or apply online", "Bring your eID and proof of address. Some banks allow opening via itsme."),
        (3, "Activate account", "Receive your debit card and set up online banking access."),
    ],
    "housing": [
        (1, "Search for housing", "Use platforms like Immoweb, Zimmo, or local real estate agents."),
        (2, "Sign rental contract", "Review terms, sign the lease, and pay the deposit into a blocked bank account."),
        (3, "Register your address", "Go to your municipality within 8 days to register your new address."),
    ],
    "immigration": [
        (1, "Check visa requirements", "Verify if you need a visa based on nationality at dofi.ibz.be."),
        (2, "Register at municipality", "After arrival, register at your local municipality with your passport and supporting documents."),
        (3, "Obtain residence card", "Complete the verification process and obtain your residence card (A, B, or F card)."),
    ],
    "just moved": [
        (1, "Register address", "Visit your municipality within 8 days with ID and proof of address."),
        (2, "Arrange utilities", "Set up or transfer electricity, gas, water, and internet contracts."),
        (3, "Notify contacts", "Inform your bank, employer, mutuality, and insurances of your new address."),
    ],
    "new in belgium": [
        (1, "Register at municipality", "Bring your passport/ID and residence documents to register at the local town hall."),
        (2, "Join mutuality and open bank", "Choose a health insurance fund and open a Belgian bank account."),
        (3, "Start integration", "Register for the integration course (inburgering) if applicable in your region."),
    ],
    "new job": [
        (1, "Verify work authorization", "Ensure your residence/work permit allows employment in Belgium."),
        (2, "Provide employer details", "Give your employer your eID info, bank account number, and social security number."),
        (3, "Check tax and insurance", "Verify Tax-on-web status and confirm mutuality registration."),
    ],
    "need a doctor": [
        (1, "Find a GP", "Search on 1733 helpline, doctoranytime.be, or your mutuality's directory."),
        (2, "Book appointment", "Call or book online. Bring your eID and mutuality card."),
        (3, "Submit receipt", "After the visit, submit the medical receipt to your mutuality for reimbursement."),
    ],
    "work permit": [
        (1, "Check requirements", "Determine if you need a single permit based on nationality and employment type."),
        (2, "Employer applies", "Your employer submits the combined permit application to the regional authority."),
        (3, "Receive permit", "Once approved, collect your residence card with work authorization at your municipality."),
    ],
    "driving license": [
        (1, "Pass theory exam", "Study the Belgian traffic code and pass the theory exam at an examination center."),
        (2, "Practice driving", "Choose between a driving school or provisional license (with guide) to practice."),
        (3, "Pass practical exam", "Book and pass the practical driving test to receive your Belgian driving license."),
    ],
    "self employed": [
        (1, "Register at KBO/BCE", "Register your business at the Crossroads Bank for Enterprises via a business counter."),
        (2, "Join social insurance fund", "Affiliate with a social insurance fund for self-employed and start quarterly contributions."),
        (3, "Register for VAT", "Obtain a VAT number and set up your invoicing and bookkeeping."),
    ],
    "marriage": [
        (1, "Collect documents", "Obtain birth certificates, proof of identity, proof of residence, and any foreign document legalizations."),
        (2, "Declare at municipality", "Submit your marriage declaration at the town hall at least 14 days before the ceremony."),
        (3, "Civil ceremony", "Attend the civil ceremony at the town hall with your witnesses."),
    ],
    "rental contract": [
        (1, "Review terms", "Check rent amount, deposit, duration, notice period, and maintenance responsibilities."),
        (2, "Sign and register", "Sign the contract and ensure it is registered with the regional authorities."),
        (3, "Pay deposit", "Transfer the deposit to a blocked bank account in both names."),
    ],
    "residence permit": [
        (1, "Prepare documents", "Collect identity documents, visa (if applicable), and supporting evidence for your stay."),
        (2, "Apply at municipality", "Submit your application at the local population desk."),
        (3, "Follow verification", "Attend any requested appointments and check status until your card is issued."),
    ],
    "child benefit": [
        (1, "Register birth", "Register your child's birth at the municipality."),
        (2, "Apply to regional fund", "Contact your regional family allowance fund (Groeipakket in Flanders, FAMIWAL in Wallonia)."),
        (3, "Receive payments", "Benefits are paid monthly; amounts adjust with age and family situation."),
    ],
    "waste recycling": [
        (1, "Learn sorting rules", "Check your municipality's waste calendar for collection days and sorting guidelines."),
        (2, "Use correct bags", "Use PMD (blue), paper (yellow), organic (green), and residual waste bags as prescribed."),
        (3, "Visit recycling park", "Bring bulky items, electronics, and hazardous waste to your local containerpark."),
    ],
    "pension": [
        (1, "Check mypension.be", "Log in to mypension.be with eID or itsme to view your accrued pension rights."),
        (2, "Plan supplementary savings", "Consider second-pillar employer plans and third-pillar personal pension savings."),
        (3, "Apply when eligible", "Apply for your pension through the Federal Pension Service when approaching retirement age."),
    ],
    "insurance": [
        (1, "Assess your needs", "Determine which insurances are mandatory (car, fire) and which are recommended (familiale, hospitalization)."),
        (2, "Compare offers", "Use comparison sites or a broker to find competitive premiums and coverage."),
        (3, "Sign policies", "Sign the contracts and keep your policy documents accessible for claims."),
    ],
    "voting": [
        (1, "Check registration", "Verify you are registered on the voter list at your municipality."),
        (2, "Receive convocation", "You will receive a convocation letter with your assigned polling station before election day."),
        (3, "Vote on election day", "Bring your convocation and eID to the polling station and cast your vote."),
    ],
    "childcare": [
        (1, "Research options", "Look into daycare (crèche/kinderdagverblijf), childminders, or after-school care in your area."),
        (2, "Register early", "Sign up as soon as possible, ideally during pregnancy, to secure a spot."),
        (3, "Confirm and start", "Confirm the placement, arrange payment, and keep receipts for tax deduction."),
    ],
}

# ---------------------------------------------------------------------------
# Related topic pairs  (source_slug, target_slug, note)
# ---------------------------------------------------------------------------

_RELATED_PAIRS: list[tuple[str, str, str]] = [
    ("municipality", "address-registration", "Address registration is done at the municipality."),
    ("municipality", "eid", "eID is requested at the municipality."),
    ("healthcare", "mutuality", "Mutuality provides healthcare reimbursement."),
    ("healthcare", "pharmacy", "Pharmacies dispense prescribed medication."),
    ("healthcare", "need-a-doctor", "Finding a doctor is the first healthcare step."),
    ("mutuality", "need-a-doctor", "Doctor visits are reimbursed via mutuality."),
    ("taxes", "tax-on-web", "Tax-on-web is the online filing system."),
    ("taxes", "self-employed", "Self-employed have specific tax obligations."),
    ("housing", "rental-contract", "A rental contract is needed for housing."),
    ("housing", "tenant-rights", "Tenant rights protect renters."),
    ("housing", "utilities", "Utilities must be arranged for new housing."),
    ("housing", "address-registration", "Register your address after moving."),
    ("employment", "vdab", "VDAB serves Flanders job seekers."),
    ("employment", "actiris", "Actiris serves Brussels job seekers."),
    ("employment", "forem", "Forem serves Wallonia job seekers."),
    ("employment", "work-permit", "Non-EU workers may need a work permit."),
    ("employment", "new-job", "Starting a new job requires several admin steps."),
    ("immigration", "immigration-office", "The Immigration Office manages residence procedures."),
    ("immigration", "residence-permit", "A residence permit is part of immigration."),
    ("immigration", "just-moved", "Just moved covers first steps after arrival."),
    ("new-in-belgium", "just-moved", "Overlapping guidance for newcomers."),
    ("new-in-belgium", "municipality", "First step is municipality registration."),
    ("new-in-belgium", "mutuality", "Joining a mutuality is an early step."),
    ("new-in-belgium", "bank-account", "Opening a bank account is essential."),
    ("new-job", "taxes", "New job affects tax filing."),
    ("new-job", "social-security", "Employment triggers social security contributions."),
    ("social-security", "pension", "Pension is a pillar of social security."),
    ("social-security", "child-benefit", "Child benefit is part of social security."),
    ("self-employed", "insurance", "Self-employed need various insurances."),
    ("self-employed", "pension", "Self-employed contribute to their own pension."),
    ("driving-license", "transport", "Driving license relates to transport."),
    ("marriage", "municipality", "Marriage is declared at the municipality."),
    ("childcare", "child-benefit", "Child benefit helps cover childcare costs."),
    ("consumer-rights", "digital-services", "Many purchases and services are digital."),
    ("public-services-portal", "digital-services", "Digital services are accessed via portals."),
    ("public-services-portal", "eid", "eID is used to authenticate on portals."),
    ("voting", "public-holidays", "Election day logistics and public holiday overlap."),
    ("waste-recycling", "municipality", "Waste collection is organized by municipality."),
    ("rental-contract", "tenant-rights", "Tenant rights complement the rental contract."),
]


def seed_initial_data(conn: sqlite3.Connection) -> None:
    """Populate the knowledge DB with all 42 Belgium KB topics, follow-ups, steps, and relations."""
    from anora_core.knowledge.belgium_kb import BELGIUM_KB_LOCALIZED, _belgium_keyword_map

    count_new = 0
    count_skip = 0
    slugs_inserted: list[str] = []

    for topic_key, content_dict in BELGIUM_KB_LOCALIZED.items():
        slug = topic_key.replace(" ", "-")
        title = topic_key.title()
        content = content_dict.get("english", "")
        category = _TOPIC_CATEGORIES.get(topic_key, "General")

        # Build keyword list from the keyword map + the topic words
        kw_from_map = _belgium_keyword_map.get(topic_key, [])
        slug_words = [w for w in topic_key.lower().split() if len(w) > 2]
        keywords = list(dict.fromkeys(kw_from_map + slug_words))  # dedupe, preserve order

        existing = get_topic_id(conn, slug)
        if existing is not None:
            count_skip += 1
            continue

        add_topic(
            conn,
            slug=slug,
            title=title,
            content=content,
            category=category,
            regions=["BE"],
            languages=["en", "nl", "fr"],
            keywords=keywords,
        )
        slugs_inserted.append(slug)
        count_new += 1

        # Follow-ups
        for question, answer, order in _TOPIC_FOLLOWUPS.get(topic_key, []):
            add_follow_up(conn, slug, question, answer, order)

        # Procedure steps
        for step_num, step_title, step_details in _TOPIC_STEPS.get(topic_key, []):
            add_step(conn, slug, step_num, step_title, step_details)

    # Related topic links (only between topics that exist)
    for src_slug, tgt_slug, note in _RELATED_PAIRS:
        if get_topic_id(conn, src_slug) and get_topic_id(conn, tgt_slug):
            try:
                link_related(conn, src_slug, tgt_slug, note)
            except Exception:
                pass  # skip if already linked

    print(f"Seeded {count_new} new topics, skipped {count_skip} existing. Total KB topics: {len(BELGIUM_KB_LOCALIZED)}.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage Jarvis knowledge SQLite database")
    parser.add_argument("--db", default=str(DB_PATH), help="Path to SQLite database file")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="Create schema")
    sub.add_parser("seed", help="Insert starter data (demo + full Belgium KB)")
    sub.add_parser("seed-belgium", help="Seed all 42 Belgium KB topics with follow-ups and steps")

    p_add = sub.add_parser("add-topic", help="Add a topic")
    p_add.add_argument("--slug", required=True)
    p_add.add_argument("--title", required=True)
    p_add.add_argument("--content", required=True)
    p_add.add_argument("--category", default="General")
    p_add.add_argument("--regions", default="BE", help="Comma-separated, e.g. BE,EU")
    p_add.add_argument("--langs", default="en", help="Comma-separated, e.g. en,nl,fr")
    p_add.add_argument("--keywords", default="", help="Comma-separated keywords")

    p_follow = sub.add_parser("add-followup", help="Add follow-up QA for a topic")
    p_follow.add_argument("--topic", required=True, help="Topic slug")
    p_follow.add_argument("--question", required=True)
    p_follow.add_argument("--answer", required=True)
    p_follow.add_argument("--order", type=int, default=1)

    p_step = sub.add_parser("add-step", help="Add/update a step in a multi-step procedure")
    p_step.add_argument("--topic", required=True, help="Topic slug")
    p_step.add_argument("--number", required=True, type=int)
    p_step.add_argument("--title", required=True)
    p_step.add_argument("--details", required=True)

    p_link = sub.add_parser("link-related", help="Link related topics")
    p_link.add_argument("--source", required=True)
    p_link.add_argument("--target", required=True)
    p_link.add_argument("--note", default="")
    p_link.add_argument("--one-way", action="store_true")

    p_list = sub.add_parser("list-topics", help="List topics")
    p_list.add_argument("--region", default=None)
    p_list.add_argument("--lang", default=None)

    p_suggest = sub.add_parser("suggest", help="Find topics by keyword overlap")
    p_suggest.add_argument("--query", required=True)
    p_suggest.add_argument("--limit", type=int, default=5)

    p_show = sub.add_parser("show", help="Show one topic with drill-down content")
    p_show.add_argument("--topic", required=True, help="Topic slug")

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    db_path = Path(args.db)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    with connect(db_path) as conn:
        if args.command == "init":
            init_db(conn)
            print(f"Initialized schema at: {db_path}")
            return

        if args.command == "seed":
            init_db(conn)
            seed(conn)
            seed_initial_data(conn)
            print(f"Seed complete at: {db_path}")
            return

        if args.command == "seed-belgium":
            init_db(conn)
            seed_initial_data(conn)
            return

        if args.command == "add-topic":
            init_db(conn)
            topic_id = add_topic(
                conn,
                slug=args.slug,
                title=args.title,
                content=args.content,
                category=args.category,
                regions=[x.strip() for x in args.regions.split(",")],
                languages=[x.strip() for x in args.langs.split(",")],
                keywords=[x.strip() for x in args.keywords.split(",")],
            )
            print(f"Added topic #{topic_id}: {args.slug}")
            return

        if args.command == "add-followup":
            init_db(conn)
            add_follow_up(conn, args.topic, args.question, args.answer, args.order)
            print(f"Added follow-up for: {args.topic}")
            return

        if args.command == "add-step":
            init_db(conn)
            add_step(conn, args.topic, args.number, args.title, args.details)
            print(f"Upserted step {args.number} for: {args.topic}")
            return

        if args.command == "link-related":
            init_db(conn)
            link_related(
                conn,
                source_slug=args.source,
                target_slug=args.target,
                note=args.note,
                bidirectional=not args.one_way,
            )
            print(f"Linked {args.source} -> {args.target}")
            return

        if args.command == "list-topics":
            init_db(conn)
            rows = list_topics(conn, region=args.region, lang=args.lang)
            if not rows:
                print("No topics found.")
                return
            for row in rows:
                print(f"- {row['slug']}: {row['title']} [{row['category']}]")
            return

        if args.command == "suggest":
            init_db(conn)
            rows = suggest_topics(conn, args.query, args.limit)
            if not rows:
                print("No suggestions.")
                return
            for row in rows:
                print(f"- {row['slug']}: {row['title']} (score={row['score']})")
            return

        if args.command == "show":
            init_db(conn)
            result = show_topic(conn, args.topic)
            topic = result["topic"]
            if topic is None:
                print("Topic not found.")
                return

            print(f"{topic['title']} ({topic['slug']})")
            print(topic["content"])

            if result["followups"]:
                print("\nFollow-up Q&A:")
                for item in result["followups"]:
                    print(f"- Q: {item['question']}")
                    print(f"  A: {item['answer']}")

            if result["steps"]:
                print("\nProcedure steps:")
                for step in result["steps"]:
                    print(f"{step['step_number']}. {step['title']} - {step['details']}")

            if result["related"]:
                print("\nRelated topics:")
                for rel in result["related"]:
                    note = f" ({rel['note']})" if rel["note"] else ""
                    print(f"- {rel['slug']}: {rel['title']}{note}")
            return


if __name__ == "__main__":
    main()

"""Response templates — comprehensive multilingual response patterns."""

from __future__ import annotations

from typing import Dict, Optional


class ResponseTemplate:
    """Enhanced multilingual response patterns with context awareness"""

    # Response patterns with placeholders {var}
    TEMPLATES = {
        "appointment_doctor": {
            "en": [
                "To book a doctor appointment in Belgium: 1) Find a GP near you, 2) Call or visit their clinic, 3) After visiting, keep receipts for reimbursement through your mutuality ({mutuality}).",
                "Belgian healthcare: Choose your GP, pay at visit, submit receipt to your mutuality for reimbursement. Typical fee: €20-30.",
                "Missing a doctor? Go to your local municipality for a GP list, or contact your mutuality ({mutuality}) for recommendations.",
            ],
            "nl": [
                "Doktersafspraak in België: 1) Zoek een huisarts in jouw buurt, 2) Bel of bezoek de praktijk, 3) Na het consult indiening bij je mutualiteit ({mutuality}).",
                "Belgische gezondheidszorg: Kies uw huisarts, betaal bij bezoek, dien bon in bij uw ziekenfonds voor terugbetaling.",
                "Hulp nodig? Ga naar je gemeente voor huisartslijst of neem contact op met je mutualiteit ({mutuality}).",
            ],
            "fr": [
                "Rendez-vous médecin en Belgique: 1) Trouvez un médecin généraliste, 2) Appelez ou visitez le cabinet, 3) Après consultation, soumettez reçu à votre mutualité ({mutuality}).",
                "Santé en Belgique: Choisissez votre médecin, payez à la visite, remettez le reçu à votre mutualité pour remboursement.",
                "Besoin d'aide? Allez à votre commune pour une liste de médecins ou contactez votre mutualité ({mutuality}).",
            ],
        },
        "tax": {
            "en": [
                "Belgian taxes: File annual declaration via Tax-on-web at myminfin.be. Deadline typically end of June. Need your salary slips and employer documents.",
                "Tax-on-web: Log in with eID or itsme app. The system pre-fills employer data. Submission is usually free.",
                "Late tax filing? Early filing saves you time. Penalties apply after the deadline. FPS Finance portal: finances.belgium.be",
            ],
            "nl": [
                "Belgische belastingen: Dien jaarlijkse aangifte in via Tax-on-web op myminfin.be. Deadline meestal eind juni. Je hebt salarisbonnen en werkgeversgegevens nodig.",
                "Tax-on-web: Log in met eID of itsme-app. Systeem vult werkgeversgegevens in. Indiening is gratis.",
                "Belastingaangifte te laat? Vroeg indienen bespaart je tijd. Boetes gelden na indiendatum. FOD Financiën: finances.belgium.be",
            ],
            "fr": [
                "Impôts belges: Déposez déclaration annuelle via Tax-on-web sur myminfin.be. Délai généralement fin juin. Vous avez besoin de fiches de paie et documents employeur.",
                "Tax-on-web: Connectez-vous avec eID ou app itsme. Le système pré-remplit les données employeur. La soumission est gratuite.",
                "Impôts en retard? Le dépôt rapide vous économise du temps. Les pénalités s'appliquent après la date limite. SPF Finances: finances.belgium.be",
            ],
        },
        "municipality": {
            "en": [
                "Your municipality handles: address registration, ID updates, birth/marriage/death certificates, residence documents. Bring your ID and proof of address.",
                "Address registration in Belgium: You must register within 8 days of moving. Visit your local municipality office with ID and proof of residence.",
                "Moving in Belgium? Contact your old and new municipalities. Old one removes you, new one registers you.",
            ],
            "nl": [
                "Gemeente verzorgt: adresregistratie, ID-updates, geboorte/huwelijks-/overlijdensbewijzen, verblijfsdocumenten. Neem je ID en adresbewijs mee.",
                "Adresregistratie België: Je moet je inschrijven binnen 8 dagen na verhuizing. Bezoek je gemeente met ID en adresbewijs.",
                "Verhuizing in België? Neem contact op met je oude en nieuwe gemeente. Oude haalt je eruit, nieuwe schrijft je in.",
            ],
            "fr": [
                "Commune gère: enregistrement adresse, mise à jour ID, certificats naissance/mariage/décès, documents séjour. Apportez votre ID et preuve adresse.",
                "Enregistrement adresse Belgique: Vous devez vous inscrire dans les 8 jours suivant votre déménagement. Visitez votre commune avec ID et preuve résidence.",
                "Déménagement Belgique? Contactez vieille et nouvelle commune. Vieille vous retire, nouvelle vous enregistre.",
            ],
        },
        "transport": {
            "en": [
                "Belgium transport: SNCB/NMBS trains, De Lijn buses in Flanders, TEC in Wallonia, STIB/MIVB in Brussels. Websites: belgiantrain.be, delijn.be, letec.be, stib-mivb.be",
                "Train in Belgium? Check SNCB/NMBS website or app for schedules and prices. Monthly passes and corporate discounts available.",
                "Public transport tips: Buy a smartcard for weekly/monthly passes. Check regional provider for your area.",
            ],
            "nl": [
                "Belgisch vervoer: NMBS/SNCB treinen, De Lijn in Vlaanderen, TEC in Wallonië, MIVB/STIB in Brussel. Sites: belgiantrain.be, delijn.be, letec.be, stib-mivb.be",
                "Trein België? Check NMBS/SNCB-site of app voor schema's en prijzen. Maandkaarten en bedrijfskorting beschikbaar.",
                "Openvervoer: Koop smartcard voor week/maandkaarten. Check regionale vervoerder voor jouw gebied.",
            ],
            "fr": [
                "Transport Belgique: SNCB/NMBS trains, De Lijn bus Flandre, TEC Wallonie, STIB/MIVB Bruxelles. Sites: belgiantrain.be, delijn.be, letec.be, stib-mivb.be",
                "Train Belgique? Consultez SNCB/NMBS site ou app pour horaires prix. Passes mensuels et réductions entreprise disponibles.",
                "Transport en commun: Achetez smartcard pour passes semaine/mois. Vérifiez prestataire régional pour votre zone.",
            ],
        },
        "pharmacy_duty": {
            "en": [
                "Duty pharmacy in Belgium: In Flanders call 0900 10 500 or visit apotheek.be. In Wallonia and Brussels visit pharmacie.be. The address is also posted on every pharmacy door.",
                "Finding a night/weekend pharmacy: Visit apotheek.be (Flanders) or pharmacie.be (Wallonia/Brussels) and enter your postal code for the nearest duty pharmacy.",
                "Emergency pharmacy: Every area has a rotating duty pharmacy at night and weekends. Check apotheek.be or pharmacie.be, or ask your doctor or municipality.",
            ],
            "nl": [
                "Wachtapotheek in België: In Vlaanderen bel 0900 10 500 of bezoek apotheek.be. In Brussel en Wallonië: pharmacie.be. Het adres staat ook op de deur van elke apotheek.",
                "Nachtapotheek vinden: Ga naar apotheek.be (Vlaanderen) of pharmacie.be (Brussel/Wallonië), vul je postcode in voor de dichtstbijzijnde wachtapotheek.",
                "Elke buurt heeft een roterende wachtapotheek 's nachts en in het weekend. Check apotheek.be of vraag aan je huisarts of gemeente.",
            ],
            "fr": [
                "Pharmacie de garde en Belgique: À Bruxelles et en Wallonie visitez pharmacie.be. En Flandre: apotheek.be ou appelez le 0900 10 500. L'adresse est aussi affichée sur la porte de chaque pharmacie.",
                "Trouver une pharmacie de nuit: Visitez pharmacie.be (Wallonie/Bruxelles) ou apotheek.be (Flandre), entrez votre code postal pour la pharmacie de garde la plus proche.",
                "Chaque quartier a une pharmacie de garde tournante la nuit et le week-end. Consultez pharmacie.be ou demandez à votre médecin ou commune.",
            ],
        },
        "holidays": {
            "en": [
                "Belgian public holidays (all regions): Jan 1, Easter Monday, May 1 (Labour Day), Ascension, Whit Monday, Jul 21 (National Day), Aug 15, Nov 1, Nov 11 (Armistice), Dec 25. School calendars differ per community.",
                "School holidays in Belgium differ by linguistic community: Flemish, French, German-speaking. Approximate breaks: autumn (~Oct 30), Christmas (~Dec 22–Jan 6), carnival (~Feb), spring (~April), summer (Jul–Aug).",
                "Regional days: July 11 (Flemish Community Day), September 27 (Wallonia Day), May 9 (Brussels Iris Day). These are not mandatory bank holidays in every region.",
            ],
            "nl": [
                "Belgische feestdagen (alle regio's): 1 jan, Paasmaandag, 1 mei (Dag van de Arbeid), Hemelvaartsdag, Pinkstermaandag, 21 jul (Nationale Feestdag), 15 aug, 1 nov, 11 nov (Wapenstilstand), 25 dec. Schoolvakanties verschillen per gemeenschap.",
                "Schoolvakanties in België per taalgemeenschap: herfst (~30 okt), kerst (~22 dec–6 jan), krokusvakantie (~feb), paas (~april), zomer (jul–aug).",
                "Gewestdagen: 11 juli (Vlaamse Gemeenschapsdag), 27 september (Dag van Wallonië), 9 mei (Dag van de Iris – Brussel). Niet overal verplichte vrije dag.",
            ],
            "fr": [
                "Jours fériés belges (toutes régions): 1 jan, Lundi de Pâques, 1 mai (Fête du Travail), Ascension, Lundi de Pentecôte, 21 juil (Fête Nationale), 15 août, 1 nov, 11 nov (Armistice), 25 déc. Vacances scolaires par communauté.",
                "Vacances scolaires en Belgique par communauté linguistique: toussaint (~30 oct), Noël (~22 déc–6 jan), carnaval (~fév), Pâques (~avril), été (juil–août).",
                "Fêtes régionales: 11 juillet (Flandre), 27 septembre (Wallonie), 9 mai (Iris – Bruxelles). Pas forcément un jour chômé dans toutes les régions.",
            ],
        },
        "ebox": {
            "en": [
                "eBox is Belgium's official digital mailbox for government documents. Activate at myebox.be using your eID card or itsme app. Senders include FPS Finance, municipalities, and federal agencies.",
                "Once your eBox is activated, official documents arrive digitally. Some senders will stop sending paper mail. Access your eBox at myebox.be or through the government apps using eID or itsme.",
                "eBox setup: 1) Go to myebox.be, 2) Sign in with eID or itsme, 3) Activate your eBox, 4) Set notification preferences so you don't miss important documents.",
            ],
            "nl": [
                "eBox is de officiële digitale brievenbus van de Belgische overheid. Activeer via myebox.be met je eID-kaart of itsme-app. Afzenders: FOD Financiën, gemeenten en federale instanties.",
                "Na activering ontvang je officiële documenten digitaal. Sommige afzenders stoppen met papier sturen. Toegang via myebox.be met eID of itsme.",
                "eBox activeren: 1) Ga naar myebox.be, 2) Log in met eID of itsme, 3) Activeer je eBox, 4) Stel meldingsvoorkeuren in zodat je geen documenten mist.",
            ],
            "fr": [
                "eBox est la boîte aux lettres numérique officielle belge pour les documents gouvernementaux. Activez sur myebox.be avec votre carte eID ou l'app itsme. Expéditeurs: SPF Finances, communes et agences fédérales.",
                "Une fois activée, votre eBox reçoit les documents officiels numériquement. Certains expéditeurs arrêtent l'envoi papier. Accès via myebox.be avec eID ou itsme.",
                "Activation eBox: 1) Aller sur myebox.be, 2) Se connecter avec eID ou itsme, 3) Activer votre eBox, 4) Configurer les notifications pour ne manquer aucun document.",
            ],
        },
        "fallback": {
            "en": "I can help with Belgian information. Try asking about: doctor appointments, taxes, municipality services, transport, duty pharmacy, holidays, eBox, housing, work, or immigration.",
            "nl": "Ik kan helpen met Belgische informatie. Stel vragen over: doktersafspraken, belastingen, gemeentelijke diensten, vervoer, wachtapotheek, feestdagen, eBox, wonen, werk of immigratie.",
            "fr": "Je peux aider avec informations belges. Posez questions sur: rendez-vous médecin, impôts, services commune, transport, pharmacie de garde, jours fériés, eBox, logement, travail ou immigration.",
        },
    }

    # Maps full language names (used by anora.py core) to ISO codes (used by extensions)
    _LANG_NAME_TO_ISO: Dict[str, str] = {
        "english": "en",
        "dutch": "nl",
        "french": "fr",
    }

    @staticmethod
    def get_response(topic: str, language: str, context: Optional[Dict] = None) -> str:
        """Get templated response with context substitution"""
        templates = ResponseTemplate.TEMPLATES.get(topic, ResponseTemplate.TEMPLATES["fallback"])

        # Normalize full language names ("dutch", "french") to ISO codes ("nl", "fr")
        language = ResponseTemplate._LANG_NAME_TO_ISO.get(language.lower(), language)

        if language not in templates:
            language = "en"

        responses = templates[language]
        # Return first response, or rotate based on context if provided
        response = responses[0] if isinstance(responses, list) else responses

        # Substitute context variables
        if context:
            for key, value in context.items():
                response = response.replace(f"{{{key}}}", str(value))

        return response

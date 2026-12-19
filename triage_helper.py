import re


def normalize_message(message):
    """Normalize text for keyword matching while preserving Unicode letters."""
    text = str(message).casefold()
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    return " " + " ".join(text.split()) + " "


def phrase_found(normalized_message, phrases):
    """Match whole words or phrases so short terms do not match inside words."""
    normalized_message = (
        normalized_message
        if normalized_message.startswith(" ") and normalized_message.endswith(" ")
        else normalize_message(normalized_message)
    )
    for phrase in phrases:
        normalized_phrase = normalize_message(phrase).strip()
        if normalized_phrase and f" {normalized_phrase} " in normalized_message:
            return True
    return False


def mask_sensitive_data(text):
    """Mask common sensitive details in a ticket summary."""
    text = str(text)

    # Email address
    text = re.sub(
        r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
        "[EMAIL REDACTED]",
        text,
        flags=re.IGNORECASE,
    )

    # Labeled phone/mobile number
    text = re.sub(
        r"(?i)\b(phone|mobile|contact number)\b"
        r"\s*(?:is|:|=)?\s*\+?[\d][\d\s().-]{7,}\d",
        r"\1: [PHONE REDACTED]",
        text,
    )

    # Labeled password, OTP, passcode or verification code
    text = re.sub(
        r"(?i)\b(password|passcode|otp|verification code|one[- ]time code)"
        r"\b\s*(?:is|:|=)?\s*[A-Za-z0-9@#$!_-]+",
        r"\1: [REDACTED]",
        text,
    )

    # Labeled credit/debit card number
    text = re.sub(
        r"(?i)\b(credit card|debit card|card number)\b"
        r"\s*(?:is|:|=)?\s*(?:\d[ -]?){13,19}",
        r"\1: [CARD REDACTED]",
        text,
    )

    # Also mask common card/phone values when a customer enters no label.
    text = re.sub(
        r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)",
        "[CARD REDACTED]",
        text,
    )
    text = re.sub(
        r"(?<!\w)\+?\d(?:[\s().-]*\d){8,14}(?!\w)",
        "[PHONE REDACTED]",
        text,
    )

    return text

NEGATIVE_ESCALATION_THRESHOLD = 3


HIGH_RISK_GROUPS = {
    "Possible account compromise": [
        "account hacked",
        "my account was hacked",
        "my account got hacked",
        "my account has been hacked",
        "someone hacked my account",
        "account compromised",
        "my account is compromised",
        "my account was compromised",
        "unauthorized access",
        "unauthorized access to my account",
        "someone accessed my account",
        "someone accessed my account without permission",
        "mera account hack",
        "mera account hack ho gaya",
        "mera account hack ho gya",
        "mera account kisi ne hack kiya",
        "मेरा अकाउंट हैक", "मेरा खाता हैक", "cuenta hackeada", "compte piraté",
    ],
    "Possible duplicate payment": [
        "charged twice",
        "double charged",
        "duplicate charge",
        "duplicate payment",
        "payment do baar",
        "do baar charge",
    ],
    "Possible legal complaint": [
        "legal action",
        "i will sue",
        "sue the company",
        "lawyer",
        "court case",
        "police complaint",
        "kanuni karwai", "acción legal", "demanda legal", "action en justice",
    ],
    "Possible safety issue": [
        "product caught fire",
        "product exploded",
        "unsafe product",
        "i got injured",
        "i got hurt",
        "chot lagi",
        "aag lag",
    ],
}


SENTIMENT_PHRASES = {
    "positive": [
        "thanks", "thank you", "great", "happy", "satisfied", "good",
        "resolved", "fixed", "problem solved", "issue solved", "all good",
        "shukriya", "dhanyawad", "badhiya", "theek ho gaya", "sahi ho gaya",
        "solve ho gaya", "धन्यवाद", "बहुत अच्छा", "बढ़िया", "खुश हूं",
        "समस्या हल हो गई", "ठीक हो गया", "gracias", "muchas gracias",
        "excelente", "genial", "estoy feliz", "estoy satisfecho",
        "problema resuelto", "merci", "très bien", "excellent",
        "je suis satisfait", "je suis contente", "problème résolu",
    ],
    "frustrated": [
        "angry", "frustrated", "disappointed", "terrible", "unacceptable",
        "furious", "annoyed", "irritated", "fed up", "worst", "useless",
        "not good", "not happy", "not satisfied", "not resolved", "not fixed",
        "not helpful", "does not work", "doesn't work", "still waiting",
        "gussa", "pareshan", "bahut pareshan", "bekaar", "bakwas", "nirash",
        "tang aa gaya", "sahi nahi", "theek nahi", "kaam nahi kar raha",
        "गुस्सा", "परेशान", "निराश", "बेकार", "बकवास", "ठीक नहीं",
        "अच्छा नहीं", "काम नहीं कर रहा",
        "बहुत परेशान", "बहुत खराब", "नाराज़", "enojado", "enojada",
        "molesto", "molesta", "frustrado", "frustrada", "decepcionado",
        "decepcionada", "horrible", "estoy harto", "estoy harta",
        "no funciona", "no estoy satisfecho", "no estoy satisfecha",
        "no se resolvió",
        "fâché", "fâchée", "frustré", "frustrée", "déçu", "déçue",
        "mécontent", "mécontente", "inadmissible", "c est terrible",
        "ne fonctionne pas", "pas satisfait", "pas satisfaite", "pas résolu",
    ],
}

URGENT_PHRASES = [
    "urgent", "emergency", "immediately", "right away", "asap",
    "critical issue", "need help now", "turant madad", "abhi help chahiye",
    "bahut zaroori", "jaldi madad", "आपातकाल", "तुरंत मदद", "बहुत जरूरी",
    "urgente", "inmediatamente", "necesito ayuda ahora", "urgence",
    "immédiatement", "j ai besoin d aide maintenant",
]

SARCASM_PHRASES = [
    "thanks for nothing", "yeah right", "great another delay",
    "love waiting", "what a joke", "brilliant service", "wonderful service",
    "wah kya service hai", "bahut badhiya service hai", "wah kya baat hai",
    "sí claro", "muchas gracias por nada", "qué maravilla",
    "oui bien sûr", "merci pour rien", "quelle merveille",
]

LANGUAGE_MARKERS = {
    "Hinglish": [
        "mera", "mere", "meri", "mujhe", "aap", "kya", "hai", "ho",
        "nahi", "nahin", "kyu", "kaise", "karna", "batao", "kab",
        "kripya", "madad", "wapas", "bhejo",
    ],
    "English": [
        "the", "what", "where", "when", "how", "can", "could", "is",
        "are", "my", "please", "help", "order", "return", "track",
        "delivery", "refund", "account", "payment",
    ],
    "Spanish": [
        "hola", "gracias", "pedido", "paquete", "envío", "envio",
        "devolución", "devolucion", "quiero", "dónde", "donde", "ayuda",
        "rastreo", "seguimiento", "reembolso", "cuenta", "pago", "cancelar",
    ],
    "French": [
        "bonjour", "merci", "commande", "colis", "livraison",
        "remboursement", "où", "comment", "aide", "je suis", "suivi",
        "retour", "compte", "paiement", "annuler", "garantie",
    ],
}

INTENT_MARKERS = {
    "delivery": [
        "ऑर्डर नहीं आया", "ऑर्डर अभी तक नहीं आया", "मेरा पार्सल", "डिलीवरी", "ट्रैकिंग",
        "ordar", "parsal", "delivera",
        "track", "tracking", "delivery", "parcel", "shipping", "shipment",
        "order not arrived", "not delivered", "where is my order", "tracking link",
        "parcel nahi", "delivery nahi", "rastreo", "paquete", "entrega",
        "seguimiento", "livraison", "colis", "suivi", "no llegó", "no llego",
    ],
    "returns": [
        "वापस", "रिटर्न", "रिफंड", "धनवापसी",
        "devolver", "devolución", "reembolso", "rembourser", "retourner",
        "return", "refund", "send back", "waps", "wapas", "reembolso",
        "devolución", "devolucion", "retour", "remboursement",
    ],
    "cancellation": ["रद्द", "कैंसल", "cancel", "cancelled", "cancellation", "cancelar", "annuler"],
    "payments": [
        "भुगतान", "पैसे कटे", "पेमेंट",
        "payment", "charged", "charge", "billing", "charged twice", "duplicate payment",
        "pago", "cobro", "paiement", "facturé", "facture",
    ],
    "account": [
        "पासवर्ड", "खाता", "लॉगिन",
        "account", "password", "login", "hacked", "compromised", "cuenta",
        "contraseña", "contrasena", "compte", "mot de passe",
    ],
    "warranty": ["वारंटी", "गारंटी", "warranty", "guarantee", "garantía", "garantia", "garantie"],
    "exchange": ["बदलना", "एक्सचेंज", "exchange", "replace", "replacement", "cambio", "échange", "echange"],
    "support_contact": [
        "contact support", "contact the support", "support team", "call support",
        "contactar soporte", "contacto soporte", "contacter le support", "service client",
    ],
    "greeting": ["hello", "hi", "hey", "namaste", "hola", "bonjour", "good morning", "good evening"],
}


def detect_language_details(message):
    """Return a rule-based language guess and confidence for short mixed-language text."""
    text = str(message)
    if re.search(r"[\u0900-\u097F]", text):
        return {"language": "Hindi", "confidence": 0.99}

    normalized = normalize_message(text)
    words = re.findall(r"[a-záéíóúüñàâçéèêëîïôùûüÿœ]+", text.casefold())
    hits = {
        language: sum(
            1 for marker in markers
            if f" {normalize_message(marker).strip()} " in normalized
        )
        for language, markers in LANGUAGE_MARKERS.items()
    }

    if hits["Hinglish"] and hits["English"]:
        return {"language": "Hinglish", "confidence": min(0.96, 0.78 + 0.04 * hits["Hinglish"])}
    if hits["Hinglish"]:
        return {"language": "Hinglish", "confidence": min(0.91, 0.61 + 0.08 * hits["Hinglish"])}

    candidates = [(language, hits[language]) for language in ("Spanish", "French") if hits[language]]
    if candidates:
        candidates.sort(key=lambda item: item[1], reverse=True)
        if len(candidates) > 1 and candidates[0][1] == candidates[1][1]:
            return {"language": candidates[0][0], "confidence": 0.46}
        language, count = candidates[0]
        return {"language": language, "confidence": min(0.94, 0.62 + 0.09 * count)}

    if hits["English"]:
        return {"language": "English", "confidence": min(0.92, 0.62 + 0.05 * hits["English"])}
    if len(words) >= 4:
        return {"language": "English", "confidence": 0.56}
    return {"language": "English", "confidence": 0.38}


def detect_language(message):
    """Backward-compatible language guess."""
    return detect_language_details(message)["language"]


def detect_intent_details(message):
    """Classify obvious support topics and flag low-confidence/ambiguous messages."""
    normalized = normalize_message(message)
    scores = {
        intent: sum(1 for phrase in phrases if phrase_found(normalized, [phrase]))
        for intent, phrases in INTENT_MARKERS.items()
    }
    matched = [(intent, score) for intent, score in scores.items() if score]
    if not matched:
        return {"intent": "unknown", "confidence": 0.32, "ambiguous": False}

    matched.sort(key=lambda item: item[1], reverse=True)
    if len(matched) > 1 and matched[0][1] == matched[1][1]:
        return {
            "intent": "multiple",
            "confidence": 0.44,
            "ambiguous": True,
            "topics": [intent for intent, score in matched if score == matched[0][1]],
        }

    intent, score = matched[0]
    confidence = min(0.93, 0.62 + 0.10 * (score - 1))
    return {"intent": intent, "confidence": confidence, "ambiguous": False}



def analyze_sentiment(message):
    """Rule-based multilingual label and indicative confidence score."""
    normalized = normalize_message(message)
    matches = {
        label: [phrase for phrase in phrases if phrase_found(normalized, [phrase])]
        for label, phrases in SENTIMENT_PHRASES.items()
    }
    urgent_matches = [
        phrase for phrase in URGENT_PHRASES
        if phrase_found(normalized, [phrase])
    ]
    sarcasm_matches = [
        phrase for phrase in SARCASM_PHRASES
        if phrase_found(normalized, [phrase])
    ]

    if urgent_matches:
        sentiment = "urgent"
        confidence = 0.93
    elif sarcasm_matches or (
        any(phrase_found(normalized, [word]) for word in ("amazing", "excellent", "great", "wow", "thank you"))
        and any(phrase_found(normalized, [phrase]) for phrase in (
            "not delivered", "not working", "charged twice", "still waiting",
            "nobody is helping", "not resolved",
        ))
    ):
        sentiment = "sarcastic"
        confidence = 0.84
    elif matches["frustrated"]:
        sentiment = "frustrated"
        confidence = min(0.94, 0.76 + 0.08 * (len(matches["frustrated"]) - 1))
    elif any(phrase_found(normalized, [phrase]) for phrase in (
        "not delivered", "not working", "broken", "failed", "missing",
        "nobody is helping", "nobody is helping me", "no one is helping",
        "nahi aaya", "nahi hua", "no funciona", "en panne",
        "नहीं आया", "नहीं मिला", "नहीं हुआ", "no llego", "no llegó",
        "pas reçu", "pas livré", "no recibido",
    )):
        sentiment = "negative"
        confidence = 0.72
    elif matches["positive"]:
        sentiment = "positive"
        confidence = min(0.94, 0.76 + 0.08 * (len(matches["positive"]) - 1))
    else:
        sentiment = "neutral"
        confidence = 0.55

    # If both positive and negative signals occur, lower confidence because
    # keyword rules cannot reliably infer context, negation, or true sarcasm.
    if matches["positive"] and matches["frustrated"] and not sarcasm_matches:
        confidence = min(confidence, 0.62)

    language_result = detect_language_details(message)
    return {
        "sentiment": sentiment,
        "confidence_score": round(confidence, 2),
        "language": language_result["language"],
        "language_confidence": language_result["confidence"],
    }


def get_sentiment(message):
    """Backward-compatible helper returning just the sentiment label."""
    return analyze_sentiment(message)["sentiment"]


def is_resolved_text(message):
    """Recognize explicit resolution while leaving negated statements unresolved."""
    normalized = normalize_message(message)
    negatives = (
        "not resolved", "not yet resolved", "not been resolved",
        "not solved", "not fixed", "never resolved", "unresolved",
        "still waiting", "still have a problem", "still broken",
        "nahi hua", "nahi hai", "nahin hua", "नहीं हुआ", "नहीं है",
        "no resuelto", "pas résolu",
    )
    if phrase_found(normalized, negatives):
        return False
    return phrase_found(normalized, (
        "issue is resolved", "problem is resolved", "issue resolved",
        "problem solved", "issue solved", "it is fixed", "fixed now",
        "all good now", "theek ho gaya", "thik ho gaya", "sahi ho gaya",
        "solve ho gaya", "समस्या हल हो गई", "ठीक हो गया",
        "problema resuelto", "problème résolu",
    ))


def analyze_message(message, conversation_messages=None):
    """Analyze the current message and suggest handoff after repeated negative feedback."""
    conversation_messages = conversation_messages or []
    normalized_message = normalize_message(message)
    sentiment_result = analyze_sentiment(message)
    sentiment = sentiment_result["sentiment"]
    intent_result = detect_intent_details(message)

    high_risk_reason = None

    for risk_reason, phrases in HIGH_RISK_GROUPS.items():
        if phrase_found(normalized_message, phrases):
            high_risk_reason = risk_reason
            break

    previous_negative_count = 0

    for old_message in conversation_messages:
        if old_message.get("role") == "assistant" and old_message.get("resolved"):
            previous_negative_count = 0
        if old_message.get("role") != "user":
            continue
        if old_message.get("resolved") or is_resolved_text(old_message.get("content", "")):
            previous_negative_count = 0
            continue

        old_triage = old_message.get("triage") or {}
        old_sentiment = old_triage.get("sentiment")

        # Infer sentiment from the text when an older message has no triage record.
        if not old_sentiment:
            old_sentiment = get_sentiment(old_message.get("content", ""))

        if old_sentiment in {"negative", "frustrated", "sarcastic"}:
            previous_negative_count += 1

    current_negative_count = (
        1 if sentiment in {"negative", "frustrated", "sarcastic"} else 0
    )
    total_negative_count = (
        previous_negative_count + current_negative_count
    )

    if high_risk_reason:
        reason = high_risk_reason
    elif (
        sentiment in {"negative", "frustrated", "sarcastic"}
        and total_negative_count >= NEGATIVE_ESCALATION_THRESHOLD
    ):
        reason = (
            "Repeated negative messages "
            f"({total_negative_count} in this chat)"
        )
    elif sentiment == "urgent":
        reason = "Urgent customer issue"
    else:
        reason = None

    return {
        "sentiment": sentiment,
        "confidence_score": sentiment_result["confidence_score"],
        "language": sentiment_result["language"],
        "language_confidence": sentiment_result["language_confidence"],
        "intent": intent_result["intent"],
        "intent_confidence": intent_result["confidence"],
        "ambiguous_intent": intent_result.get("ambiguous", False),
        "intent_topics": intent_result.get("topics", []),
        "risk_level": (
            "high"
            if high_risk_reason or sentiment == "urgent"
            else "normal"
        ),
        "needs_human": reason is not None,
        "reason": reason,
        "negative_message_count": total_negative_count,
    }


def needs_clarification(message, has_previous_user_message=False):
    """Return True when the message is too vague to answer."""
    text = " ".join(str(message).casefold().strip().split())

    unclear_messages = {
        "help",
        "issue",
        "problem",
        "i have a problem",
        "there is a problem",
        "not working",
        "it is not working",
        "urgent",
    }

    intent = detect_intent_details(message)
    if intent["ambiguous"]:
        return True
    if intent["intent"] == "unknown" and not has_previous_user_message:
        return text in unclear_messages or len(text) < 4
    return text in unclear_messages or len(text) < 4

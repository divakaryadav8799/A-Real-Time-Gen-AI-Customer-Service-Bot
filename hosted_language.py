import re
LANGUAGES = ["Auto-detect", "English", "Hindi", "Spanish", "French"]
RETURNS = {
    "Hindi": "बिना इस्तेमाल की गई वस्तु डिलीवरी के {days} दिनों के भीतर लौटाई जा सकती है। जाँच के बाद रिफंड मूल भुगतान विधि पर भेजा जाता है।",
    "Spanish": "Los artículos sin usar se pueden devolver dentro de los {days} días posteriores a la entrega. Tras la inspección, el reembolso se envía al método de pago original.",
    "French": "Les articles inutilisés peuvent être retournés dans les {days} jours suivant la livraison. Après inspection, le remboursement est envoyé au moyen de paiement initial.",
}
POLICIES = {
    "SHP-002": (
        "A tracking link is sent after an order ships. If tracking has not updated for 3 business days, the customer should contact support with the order number.",
        "ऑर्डर भेजे जाने के बाद ट्रैकिंग लिंक भेजा जाता है। यदि 3 कारोबारी दिनों तक ट्रैकिंग अपडेट नहीं होती है, तो ऑर्डर नंबर के साथ सहायता टीम से संपर्क करें।",
        "Se envía un enlace de seguimiento cuando se despacha el pedido. Si no se actualiza durante 3 días hábiles, contacte con soporte con el número de pedido.",
        "Un lien de suivi est envoyé après l’expédition. Si le suivi ne change pas pendant 3 jours ouvrés, contactez l’assistance avec le numéro de commande."),
    "CAN-003": (
        "An order may be cancelled before it enters fulfillment. If fulfillment has started, do not promise cancellation; explain the return process instead.",
        "ऑर्डर की तैयारी शुरू होने से पहले उसे रद्द किया जा सकता है। तैयारी शुरू हो गई हो तो रद्द होने की गारंटी नहीं है। ऐसी स्थिति में वापसी की प्रक्रिया बताई जाती है।",
        "El pedido puede cancelarse antes de que comience su preparación. Si ya comenzó, no se puede prometer la cancelación; corresponde explicar la devolución.",
        "Une commande peut être annulée avant le début de sa préparation. Si elle a commencé, l’annulation ne peut pas être garantie. La procédure de retour doit alors être expliquée."),
    "PAY-004": (
        "If two charges for one order are both posted, collect the order number and escalate the issue to the payments team. Never ask for the full card number.",
        "यदि एक ऑर्डर के लिए दोनों भुगतान दर्ज हो गए हैं, तो ऑर्डर नंबर लेकर मामला भुगतान टीम को भेजें। पूरा कार्ड नंबर कभी न माँगें।",
        "Si ambos cargos de un pedido se han registrado, facilite el número de pedido para que el equipo de pagos revise el caso. Nunca se debe pedir el número completo de la tarjeta.",
        "Si les deux débits d’une commande sont comptabilisés, transmettez le numéro de commande à l’équipe des paiements pour examen. Le numéro complet de la carte ne doit jamais être demandé."),
    "ACC-005": (
        "For login problems, direct the customer to the password reset process. Never ask for their password or one-time passcode; suspected account compromise must be escalated.",
        "लॉगिन की समस्या में पासवर्ड रीसेट प्रक्रिया का उपयोग करें। पासवर्ड या एक बार इस्तेमाल होने वाला कोड साझा न करें। खाते पर अनधिकृत पहुँच का संदेह हो तो सहायता टीम को बताएँ।",
        "Para problemas de acceso, use el proceso de restablecimiento de contraseña. No comparta contraseñas ni códigos de un solo uso. Los posibles accesos no autorizados deben remitirse a soporte.",
        "En cas de problème de connexion, utilisez la procédure de réinitialisation du mot de passe. Ne partagez jamais votre mot de passe ni un code à usage unique. Un accès suspect doit être signalé à l’assistance."),
    "WAR-006": (
        "Warranty eligibility depends on the product and purchase date. If the sample policy does not state the warranty period, ask a support agent to confirm.",
        "वारंटी की पात्रता उत्पाद और खरीद की तारीख पर निर्भर करती है। अवधि स्पष्ट न हो तो सहायता प्रतिनिधि से पुष्टि करें।",
        "La garantía depende del producto y la fecha de compra. Si el plazo no está indicado, solicita confirmación a un agente de soporte.",
        "La garantie dépend du produit et de la date d’achat. Si sa durée n’est pas indiquée, demandez confirmation à un agent d’assistance."),
}
HANDOFF = {
    "English": ("A human support agent should review this issue. Reason", "Call support or select Request human support to prepare a ticket."),
    "Hindi": ("इस मामले की समीक्षा सहायता प्रतिनिधि को करनी चाहिए। कारण", "सहायता टीम को कॉल करें या टिकट बनाने के लिए Request human support चुनें।"),
    "Spanish": ("Un agente de soporte debe revisar este caso. Motivo", "Llame a soporte o seleccione Request human support para preparar un ticket."),
    "French": ("Un agent d’assistance doit examiner ce cas. Motif", "Appelez l’assistance ou choisissez Request human support pour préparer un ticket."),
}
def localized_policy(source, language):
    text = source.get("policy_text", "").removeprefix("FICTIONAL DEMO POLICY: ").strip()
    language = "Hindi" if language == "Hinglish" else language
    if language not in RETURNS:
        return text
    if source.get("policy_id") == "RET-001":
        match = re.fullmatch(r"Unused items may be returned within ([0-9]+) days of delivery[.] Refunds are sent to the original payment method after the returned item is inspected[.]", text)
        if match:
            return RETURNS[language].format(days=match.group(1))
    row = POLICIES.get(source.get("policy_id"))
    if row and text == row[0]:
        return row[{"Hindi": 1, "Spanish": 2, "French": 3}[language]]
    return text

def handoff_text(reason, language):
    language = "Hindi" if language == "Hinglish" else language
    intro, action = HANDOFF.get(language, HANDOFF["English"])
    return f"{intro}: {reason}. {action}"

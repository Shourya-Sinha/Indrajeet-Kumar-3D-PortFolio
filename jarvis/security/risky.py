"""Names of controls that deserve a question first, shared by the desktop and the browser."""

from __future__ import annotations

import re

# Pressing one of these usually cannot be taken back, or it speaks for the owner.
CONSEQUENCES = re.compile(
    r"\b(?:delete|remove|erase|uninstall|format|reset|wipe|discard|don't save|empty|send|submit|post|publish|pay|buy|purchase|order|checkout|transfer|confirm|agree|accept|allow|grant|install|sign out|log ?out|shut ?down|restart|unsubscribe|block|deactivate|close account)\b"
    r"|हटा|मिटा|भेज|भुगतान|ख़?रीद|इंस्टॉल|इंस्टाल|स्थापित|पुष्टि|सहमत|स्वीकार|अनुमति|रीसेट|फ़?ॉर्मेट|साइन आउट|लॉग ?आउट|ऑर्डर|पोस्ट|प्रकाशित|सबमिट|जमा कर|खाली कर|शट ?डाउन|पुनरारंभ|रीस्टार्ट|ब्लॉक|निष्क्रिय|सहेजें नहीं|न सहेजें",
    re.I,
)
# Fields the owner fills in personally. A "PIN code" is the postal code of an address in India, not a secret.
SECRET_FIELD = re.compile(r"passw|passcode|passphrase|\bm?-?pin\b(?!\W{0,2}code)|\botp\b|one[- ]?time|verification code|security code|\bcvv\b|\bcvc\b|card number|\bupi\b|aadhaar|\bpan (?:number|card)\b|पासवर्ड|ओटीपी|सीवीवी|पिन(?!\W{0,2}कोड)", re.I)
SECRET_AUTOCOMPLETE = re.compile(r"password|one-time-code|^cc-", re.I)

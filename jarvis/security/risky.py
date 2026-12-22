"""Names of controls that deserve a question first, shared by the desktop and the browser."""

from __future__ import annotations

import re

# Pressing one of these usually cannot be taken back, or it speaks for the owner.
CONSEQUENCES = re.compile(
    r"\b(?:delete|remove|erase|uninstall|format|reset|wipe|discard|don't save|empty|send|submit|post|publish|pay|buy|purchase|order|checkout|transfer|confirm|agree|accept|allow|grant|install|sign out|log ?out|shut ?down|restart|unsubscribe|block|deactivate|close account)\b"
    r"|हटा|मिटा|भेज|भुगतान|खरीद",
    re.I,
)
# Fields the owner fills in personally.
SECRET_FIELD = re.compile(r"passw|passcode|passphrase|\bpin\b|\botp\b|one[- ]?time|verification code|security code|\bcvv\b|\bcvc\b|card number|\bupi\b|aadhaar|\bpan (?:number|card)\b|पासवर्ड|पिन", re.I)
SECRET_AUTOCOMPLETE = re.compile(r"password|one-time-code|^cc-", re.I)

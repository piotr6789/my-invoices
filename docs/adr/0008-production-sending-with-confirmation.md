# ADR-0008: Production sending, confirmed invoice by invoice

**Status:** accepted (owner, 2026-12-07). Builds on ADR-0004.

**Decision.** The production app may send to production KSeF when configuration allows it. Each
invoice needs its own confirmation page and checkbox, and only the owner triggers it: no automatic,
batch or test sends, and no sends by an assistant working on the code. A development run cannot send
to production whatever its configuration says.

**Consequences.** Sending is irreversible, so mistakes are fixed with correcting invoices. The send
path is protected against double submission; it is exercised by tests against fakes only.

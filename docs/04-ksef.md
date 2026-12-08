# 04 — KSeF integration notes

Confidence tags: `verified` (read in the official documentation or the OpenAPI spec, or observed in the
owner's real sample files) and `unverified` (assumption). Sources: the official docs repository
`CIRFMF/ksef-docs` (clone of 2026-12-01), the live OpenAPI spec of the TEST environment (API 2.10.1,
`https://api-test.ksef.mf.gov.pl/docs/v2/openapi.json`) and the official FA(3) schema from `crd.gov.pl`.
The app itself still defaults to the fake client. One **read-only** live check against PROD was done on 2026-12-01 with the owner's go-ahead (token authentication and purchase-invoice download; nothing was sent): 8 invoices downloaded, all valid against the FA(3) schema, all parsed and byte-identical to the owner's samples.

## Environments (`verified`)
| Env | API host | Docs | Formats | QR host |
|---|---|---|---|---|
| TEST | `https://api-test.ksef.mf.gov.pl` | `/docs/v2` | FA(2), FA(3), PEF | `https://qr-test.ksef.mf.gov.pl` |
| DEMO | `https://api-demo.ksef.mf.gov.pl` | `/docs/v2` | FA(3), PEF | `https://qr-demo.ksef.mf.gov.pl` |
| PROD | `https://api.ksef.mf.gov.pl` | `/docs/v2` | FA(3), PEF | `https://qr.ksef.mf.gov.pl` |

TEST data is shared between integrators (self-signed certificates are allowed there): never send real
data to TEST or DEMO. Rate limits on TEST are ten times the production ones. The API path prefix is taken
from the OpenAPI server list (`verified` by the live read-only check: `/v2`). PROD does not yet know `GET /auth/rev2/{ref}` (404): the client falls back to `GET /auth/{ref}`.

## TEST environment verified live (2026-12-01, `verified`)
Done with synthetic data only (random fictional NIP, own certificate; nothing of the owner's):
- **Certificate login.** `scripts/ksef_test_setup.py` creates a self-signed RSA-2048 personal certificate
  (`givenName`, `surname`, `serialNumber=TINPL-<NIP>`, `commonName`, `countryName=PL`), signs an
  `AuthTokenRequest` (namespace `http://ksef.mf.gov.pl/auth/token/2.0`, `SubjectIdentifierType` =
  `certificateSubject`) with enveloped XAdES and posts it to `POST /auth/xades-signature`
  (`Content-Type: application/xml`, `?verifyCertificateChain=false`). Poll `GET /auth/{ref}`, then
  `POST /auth/token/redeem`.
- **Signature pitfall.** `signxml` writes the SignedProperties and certificate references without a
  transform, so they are digested with inclusive C14N 1.0. Using exclusive C14N for the signature made
  KSeF answer 9105 ("invalid digest"); `c14n_algorithm=http://www.w3.org/TR/2001/REC-xml-c14n-20010315`
  fixes it (and the signature then verifies locally).
- **Token.** `POST /tokens` with `{"permissions": ["InvoiceRead", "InvoiceWrite"], "description": ...}`
  returns `referenceNumber` and `token` directly; the status turns `Active` quickly.
- **Token login and purchase sync** work on TEST (`/auth/rev2/{ref}` exists there), as on PROD.
- **Send.** The app (`KSEF_ENV=test`, `KSEF_ALLOW_SEND=true`) issued a synthetic invoice and sent it:
  `POST /sessions/online` 201, `.../invoices` 202, `.../close` 204, status `200`, KSeF number stored,
  state "accepted". Nothing was sent to PROD.

## Authentication (`verified`)
Two methods give an `accessToken` (JWT, minutes) and a `refreshToken` (up to 7 days):
1. **XAdES-signed `AuthTokenRequest`** with a certificate (qualified, Trusted Profile, KSeF certificate).
2. **KSeF token**, a secret the owner generates once:
   - `POST /auth/challenge` returns `challenge` and `timestampMs`.
   - Encrypt `"<ksefToken>|<timestampMs>"` with RSA-OAEP (SHA-256, MGF1) using the Ministry's public key
     (`GET /security/public-key-certificates`, usage `KsefTokenEncryption`), then Base64.
   - `POST /auth/ksef-token` with `{challenge, contextIdentifier{type:"Nip", value}, encryptedToken}` returns
     `{authenticationToken, referenceNumber}`.
   - Poll `GET /auth/{referenceNumber}` until it succeeds, then `POST /auth/token/redeem` (works once) to
     get the token pair; `POST /auth/token/refresh` with the refresh token renews the access token.
- The **first** KSeF token can only be generated after a one-time XAdES authentication (`POST /tokens` with
  permissions such as `InvoiceRead`, `InvoiceWrite`). Plan for this in Phase 9.
- The context is the owner's NIP. A challenge lives 10 minutes.

## Sending an invoice (interactive session, `verified`)
1. Generate a 256-bit AES key and a 128-bit IV per session; encrypt the key with RSA-OAEP (SHA-256) using the
   certificate with usage `SymmetricKeyEncryption`.
2. `POST /sessions/online` with `{formCode{systemCode:"FA (3)", schemaVersion:"1-0E", value:"FA"},
   encryption{encryptedSymmetricKey, initializationVector}}` returns the session `referenceNumber`
   (valid 12 hours).
3. `POST /sessions/online/{ref}/invoices` with `{invoiceHash, invoiceSize, encryptedInvoiceHash,
   encryptedInvoiceSize, encryptedInvoiceContent}`: SHA-256 (Base64) and size of the plain XML and of the
   AES-256-CBC (PKCS#7) ciphertext; returns the invoice `referenceNumber`.
4. `POST /sessions/online/{ref}/close`; the invoice is verified asynchronously.
5. Poll `GET /sessions/{ref}/invoices/{invoiceRef}`: status `code` (200 = accepted), `ksefNumber`,
   `acquisitionDate`, `invoicingDate`, `permanentStorageDate`, `upoDownloadUrl`. The UPO is also available at
   `GET /sessions/{ref}/invoices/{invoiceRef}/upo`; rejected ones at `GET /sessions/{ref}/invoices/failed`.

## Verification rules for the XML (`verified`)
UTF-8 **without BOM**; valid against the declared schema; no processing instructions; no discouraged Unicode
characters; at most 1 000 000 bytes (3 MB with attachments, batch only). Duplicates are detected globally by
**seller NIP + `RodzajFaktury` + `P_2`** (error 440). `P_1` must not be later than the acceptance date.
Implemented in `integrations/ksef/xsd.py` and covered by tests.

## Receiving invoices (`verified`)
- `GET /invoices/ksef/{ksefNumber}` returns the XML of one invoice.
- `POST /invoices/query/metadata` (paged by `pageOffset` and `pageSize`) with `subjectType` (**`Subject2` is
  the buyer, so our purchase invoices**; `Subject1` is the seller) and `dateRange{dateType: Issue | Invoicing |
  PermanentStorage, from, to, restrictToPermanentStorageHwmDate}`. Each `InvoiceMetadata` carries
  `ksefNumber`, `invoiceNumber`, `issueDate`, `invoicingDate`, **`acquisitionDate`** (when the KSeF number was
  assigned), `permanentStorageDate`, `seller`, `buyer`, `netAmount`, `grossAmount`, **`vatAmount` (in PLN)**,
  `currency`, `invoiceType` (`Vat`, `Kor`, `Zal`, ...), `invoiceHash` and `formCode`. The response has
  `hasMore`, `isTruncated` and, for `PermanentStorage` queries, `permanentStorageHwmDate`.
- Incremental sync: query by `PermanentStorage` date using the **High Water Mark**: everything up to the HWM is
  complete and the next window starts at the HWM; deduplicate by KSeF number. Export packages
  (`POST /invoices/exports`) exist for bulk, but the metadata query is enough for a few invoices a month.
- **The date of receipt of an invoice is the date its KSeF number was assigned** (official docs). That is the
  accounting date for input VAT, so the project keys cost invoices to `acquisitionDate`.
- Limits: HTTP 429 with a `Retry-After` header must be honored; higher limits apply between 20:00 and 06:00.

## KSeF number and verification QR (`verified`)
- `NIP-YYYYMMDD-12HEX-2HEX`, 35 characters, CRC-8 (polynomial 0x07, initial value 0) over the first 32
  characters. Implemented and tested against the official example in `ksef_number.py`.
- Online mode needs one QR code ("KOD I"): `{qrHost}/invoice/{sellerNip}/{DD-MM-YYYY of P_1}/{SHA-256 of the
  XML, Base64URL}`, with the KSeF number printed under the code (or `OFFLINE` while it is unknown). It is
  generated locally from the XML. Offline mode (KOD II) is out of scope.

## Schemas (`verified`)
The official FA(3) schema (`schemat_FA(3)_v1-0E.xsd`, namespace `http://crd.gov.pl/wzor/2025/06/25/13775/`) and
its three base schemas are vendored unchanged in `backend/src/myinvoices/integrations/ksef/schemas/` (see its
README). A resolver maps the `crd.gov.pl` imports to the local copies, so validation works offline.

## Findings from the owner's real sample invoices (2026-12-01, `verified` by inspection, anonymized)

Source: one sales invoice (generated by inFakt) and nine purchase invoices from November, all FA(3), kept only
on the owner's machine (never in the repo). Nothing below contains real names, NIPs or amounts.

**File and number conventions**
- The KSeF number is `NIP-YYYYMMDD-12HEX-2HEX` (the sample files are named after it). The date part is the day
  KSeF accepted the invoice and can differ from the issue date (a sales invoice issued on the 30th was accepted
  on the 2nd of the next month).
- Files are UTF-8 (declared with or without `standalone`); parse bytes, not text decoded by the console.
- Two namespace styles occur: default namespace and a `tns:` prefix with the same namespace URI
  `http://crd.gov.pl/wzor/2025/06/25/13775/`. The parser must be namespace-aware, never prefix-based.
- Header: `KodFormularza kodSystemowy="FA (3)" wersjaSchemy="1-0E"`, `WariantFormularza 3`,
  `DataWytworzeniaFa`, optional `SystemInfo`.

**Sales invoice as sent by inFakt (reference for the builder)**
- `Podmiot1` seller (`NIP`, `Nazwa`, `Adres/KodKraju`, `AdresL1`), `Podmiot2` buyer with `JST` = 2 and `GV` = 2.
- `Fa`: `KodWaluty`, `P_1` issue date, `P_2` number, `P_6` sale date, `P_13_1` net of the 23% group, `P_14_1` VAT
  of the group, `P_15` gross; `Adnotacje` with constants (`P_16`, `P_17`, `P_18`, `P_18A` = 2,
  `Zwolnienie/P_19N` = 1, `NoweSrodkiTransportu/P_22N` = 1, `P_23` = 2, `PMarzy/P_PMarzyN` = 1);
  `RodzajFaktury` = `VAT`.
- `FaWiersz`: `NrWierszaFa`, `P_7` name, optional `P_8A` unit (a line without a unit is valid), `P_8B` quantity,
  `P_9A` unit net price, `P_11` net value, `P_12` VAT rate. **There is no per-line VAT amount**: VAT exists only
  per rate in `P_14_x`.
- `Platnosc/TerminPlatnosci/Termin`, `FormaPlatnosci` = 6 (bank transfer), `RachunekBankowy/NrRB` (26 digits
  without spaces), `SWIFT`, `NazwaBanku`.
- Numbers are written without trailing zeros where possible (`25120`, `120`, `5777.60`).

**Purchase invoices: variations the parser must handle**
- Totals per rate: `P_13_1`/`P_14_1` (23%), `P_13_2`/`P_14_2` (8%), `P_13_7` (exempt, no `P_14_7`); invoices with
  several groups exist; `P_15` is always the gross.
- Line values can be net-based (`P_9A`, `P_11`), gross-based only (`P_9B`, `P_11A`, with or without `P_11Vat`) or
  mixed; `P_12` can be a number or text such as `zw`. Units can be odd (`L`, `szt,`).
- The sale date can be `P_6` or a period `OkresFa/P_6_Od` + `P_6_Do`; `P_1M` (place of issue) is optional.
- `Rozliczenie` can add non-VAT charges so that `DoZaplaty` differs from `P_15`.
- Payment variants: `TerminPlatnosci/Termin` (+ `TerminOpis`), `FormaPlatnosci` 2 or 6, already paid
  (`Zaplacono`/`DataZaplaty`), prepayment (`PlatnoscInna`/`OpisPlatnosci`), bank account with spaces and a `PL`
  prefix or without.
- Optional blocks: `Stopka/Rejestry`, `DodatkowyOpis`, `WarunkiTransakcji/Umowy`, `NrKlienta`, `UU_ID`.
- `Adnotacje/P_16` can be 1 (the seller uses cash-basis VAT) and `Zwolnienie/P_19` with a legal-basis text
  appears on exempt invoices.

**Consequences for the design (Phase 4)**
- `CostInvoice` must carry VAT per rate, the exempt net amount, the gross and the KSeF acceptance date (from
  the number). Net/VAT totals come from `P_13_x`/`P_14_x`, not from lines.
- The accounting month of a cost invoice is the KSeF acceptance (receipt) month, not the issue date (confirmed
  by the official docs, see above).
- Input VAT may be deductible only partly for some costs; a per-invoice or per-seller deduction percentage is
  needed (OPEN-QUESTIONS).
- The XML builder must allow an empty unit and must never emit a per-line VAT amount.

## Open technical questions
- The exact status codes for rejected invoices must be read from the live spec when the send flow is built.
- Whether the sales invoice date `P_1` should be the last day of the sale month (the owner issues on that day).
- A `P_1` earlier than the day of sending makes the invoice an offline24 one (art. 106nda ust. 16), to be
  sent by the next working day; the app does not produce the offline QR code (secondary sources,
  2026-12-08).
- Behaviour during KSeF downtime (offline mode is out of scope for now).
- Token permissions needed: `InvoiceRead` (purchase invoices) and `InvoiceWrite` (sending).

## Rules we follow
- Default `KSEF_ENV=fake` (in-memory fake client). Nothing is sent to any real KSeF environment until the owner
  says so; live TEST calls only with explicit go-ahead; PRODUCTION is the very last step (`KSEF_ENV=prod`, UI
  banner, confirmation).
- Secrets only in the local `.env` or `data/`; never logged, never in the repo.
- Validate every outgoing XML against the official FA(3) XSD and KSeF's technical rules before sending.
- Contract tests use recorded, anonymized responses; live tests are opt-in and never run in CI.

### Received numbers with a non-matching checksum (tested on real data, confidence: observed)

Nine FA(2) invoices from early 2025, delivered by KSeF itself, carry numbers whose last two hex digits do not equal the CRC-8 described above. Numbers KSeF delivers are trusted by their source: the cost sync checks their shape and date but not the checksum (`KsefNumber.parse(..., verify_checksum=False)`). Typed or user-supplied numbers are still fully verified.

## KSeF certificate login (2026-12-07, `verified` on PROD, read-only)
- The app logs in with a KSeF authentication certificate (EC P-256) instead of a token: the same XAdES
  request as on TEST, signed with `ecdsa-sha256` (`integrations/ksef/xades.py`). Tokens stay supported.
- Configuration, all in the local `.env`: `MYINVOICES_KSEF_ENV=prod`, `MYINVOICES_KSEF_NIP`,
  `MYINVOICES_KSEF_CERT_FILE` and `MYINVOICES_KSEF_KEY_FILE` (relative to `data/`),
  `MYINVOICES_KSEF_KEY_PASSWORD`. Sending is refused on PROD whatever the configuration says.
- Compose no longer sets `MYINVOICES_KSEF_ENV`: its `environment` entry overrode the `.env` file.
- Switching from `fake` to a real environment: reset the sync high water mark, the fake client moves it.

## Sending to production (enabled by the owner, 2026-12-07)
- `MYINVOICES_KSEF_ALLOW_SEND=true` with `MYINVOICES_ENV=prod` and `MYINVOICES_KSEF_ENV=prod`.
- Every invoice needs its own confirmation page and checkbox. Nothing sends automatically, and the
  owner is the only one who ever triggers a production send.
- Guards against a double send: one submission at a time, the reference is committed as soon as KSeF
  has the invoice, and a pending invoice is only polled.
- Not verified on production by design; the send path was verified on TEST with token login only.
  The UPO is downloaded after acceptance, kept in the database and offered on the invoice page.

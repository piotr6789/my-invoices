"""Synthetic FA(3) documents for the KSeF tests.

They follow the structure observed in real invoices (see docs/04-ksef.md) but contain only invented
data: NIPs are generated with valid checksums at runtime and never written as literals.
"""

from myinvoices.domain.contractor import Nip
from myinvoices.integrations.ksef.ksef_number import crc8


def nip(first_nine: str) -> str:
    control = Nip.checksum_digit(first_nine)
    assert control is not None
    return f"{first_nine}{control}"


SELLER_NIP = nip("123456321")
BUYER_NIP = nip("234567891")
OTHER_NIP = nip("345678912")

NS = "http://crd.gov.pl/wzor/2025/06/25/13775/"

ANNOTATIONS = (
    "<Adnotacje><P_16>2</P_16><P_17>2</P_17><P_18>2</P_18><P_18A>2</P_18A>"
    "<Zwolnienie><P_19N>1</P_19N></Zwolnienie>"
    "<NoweSrodkiTransportu><P_22N>1</P_22N></NoweSrodkiTransportu>"
    "<P_23>2</P_23><PMarzy><P_PMarzyN>1</P_PMarzyN></PMarzy></Adnotacje>"
)


def ksef_number(
    seller: str = SELLER_NIP, day: str = "20261202", technical: str = "ABCDEF012345"
) -> str:
    """A well-formed KSeF number with a correct CRC-8."""
    data = f"{seller}-{day}-{technical}"
    return f"{data}-{crc8(data.encode()):02X}"


def sales_invoice_xml(
    *,
    seller_nip: str = SELLER_NIP,
    buyer_nip: str = BUYER_NIP,
    number: str = "1/12/2026",
    issue_date: str = "2026-12-31",
    net: str = "15000",
    vat: str = "3450",
    gross: str = "18450",
    lines: str | None = None,
    payment: str | None = None,
    extra_header: str = "",
) -> bytes:
    """A sales invoice shaped like the ones inFakt sends: one 23% group, hours plus a flat item."""
    default_lines = (
        "<FaWiersz><NrWierszaFa>1</NrWierszaFa><P_7>Rozwój oprogramowania</P_7>"
        "<P_8B>100</P_8B><P_9A>150</P_9A><P_11>15000</P_11><P_12>23</P_12></FaWiersz>"
    )
    default_payment = (
        "<Platnosc><TerminPlatnosci><Termin>2027-01-14</Termin></TerminPlatnosci>"
        "<FormaPlatnosci>6</FormaPlatnosci><RachunekBankowy>"
        f"<NrRB>{'0' * 26}</NrRB><NazwaBanku>Bank Demo S.A.</NazwaBanku>"
        "</RachunekBankowy></Platnosc>"
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<Faktura xmlns="{NS}">'
        "<Naglowek>"
        '<KodFormularza kodSystemowy="FA (3)" wersjaSchemy="1-0E">FA</KodFormularza>'
        "<WariantFormularza>3</WariantFormularza>"
        "<DataWytworzeniaFa>2026-12-31T17:00:00Z</DataWytworzeniaFa>"
        "<SystemInfo>MyInvoices</SystemInfo>"
        "</Naglowek>"
        f"<Podmiot1><DaneIdentyfikacyjne><NIP>{seller_nip}</NIP><Nazwa>Jan Przykładowy</Nazwa>"
        "</DaneIdentyfikacyjne><Adres><KodKraju>PL</KodKraju>"
        "<AdresL1>ul. Przykładowa 1, 00-000 Miasto</AdresL1></Adres></Podmiot1>"
        f"<Podmiot2><DaneIdentyfikacyjne><NIP>{buyer_nip}</NIP><Nazwa>Acme Sp. z o.o.</Nazwa>"
        "</DaneIdentyfikacyjne><Adres><KodKraju>PL</KodKraju>"
        "<AdresL1>ul. Testowa 2, 00-001 Miasto</AdresL1></Adres><JST>2</JST><GV>2</GV></Podmiot2>"
        f"<Fa><KodWaluty>PLN</KodWaluty><P_1>{issue_date}</P_1><P_2>{number}</P_2>"
        f"<P_6>{issue_date}</P_6><P_13_1>{net}</P_13_1><P_14_1>{vat}</P_14_1><P_15>{gross}</P_15>"
        f"{ANNOTATIONS}<RodzajFaktury>VAT</RodzajFaktury>{extra_header}"
        f"{lines if lines is not None else default_lines}"
        f"{payment if payment is not None else default_payment}"
        "</Fa></Faktura>"
    )
    return xml.encode("utf-8")

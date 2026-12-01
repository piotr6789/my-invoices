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


# ---- purchase invoices: the variations seen in real KSeF data (all values invented) -------------


def purchase_invoice_xml(
    *,
    prefix: str = "",
    currency: str = "PLN",
    sale: str | None = "2026-12-05",
    period: tuple[str, str] | None = None,
    groups: tuple[tuple[str, str | None, str, str | None], ...] = (
        ("P_13_1", "P_14_1", "100.00", "23.00"),
    ),
    gross: str = "123.00",
    lines: str | None = None,
    exempt_note: bool = False,
    settlement: str = "",
    payment: str | None = None,
    kind: str = "VAT",
    number: str = "FV/2026/0001",
    issue_date: str = "2026-12-05",
    seller_name: str = "Dostawca Demo S.A.",
    seller: str = OTHER_NIP,
    buyer: str = SELLER_NIP,
) -> bytes:
    """A purchase invoice shaped like real FA(3) documents; ``prefix`` is ``""`` or ``"tns:"``."""

    def t(tag: str) -> str:
        return f"{prefix}{tag}"

    declarations = f'xmlns="{NS}"' + (f' xmlns:tns="{NS}"' if prefix else "")
    totals = "".join(
        f"<{t(net)}>{net_value}</{t(net)}>"
        + (f"<{t(vat)}>{vat_value}</{t(vat)}>" if vat and vat_value else "")
        for net, vat, net_value, vat_value in groups
    )
    annotations = (
        f"<{t('Adnotacje')}><{t('P_16')}>2</{t('P_16')}><{t('P_17')}>2</{t('P_17')}>"
        f"<{t('P_18')}>2</{t('P_18')}><{t('P_18A')}>2</{t('P_18A')}><{t('Zwolnienie')}>"
        + (
            f"<{t('P_19')}>1</{t('P_19')}><{t('P_19A')}>Zwolnienie demo</{t('P_19A')}>"
            if exempt_note
            else f"<{t('P_19N')}>1</{t('P_19N')}>"
        )
        + f"</{t('Zwolnienie')}><{t('NoweSrodkiTransportu')}><{t('P_22N')}>1</{t('P_22N')}>"
        f"</{t('NoweSrodkiTransportu')}><{t('P_23')}>2</{t('P_23')}><{t('PMarzy')}>"
        f"<{t('P_PMarzyN')}>1</{t('P_PMarzyN')}></{t('PMarzy')}></{t('Adnotacje')}>"
    )
    default_lines = (
        f"<{t('FaWiersz')}><{t('NrWierszaFa')}>1</{t('NrWierszaFa')}><{t('P_7')}>Usługa demo"
        f"</{t('P_7')}><{t('P_8A')}>szt.</{t('P_8A')}><{t('P_8B')}>1</{t('P_8B')}>"
        f"<{t('P_9A')}>100.00</{t('P_9A')}><{t('P_11')}>100.00</{t('P_11')}>"
        f"<{t('P_12')}>23</{t('P_12')}></{t('FaWiersz')}>"
    )
    sale_part = (
        f"<{t('OkresFa')}><{t('P_6_Od')}>{period[0]}</{t('P_6_Od')}><{t('P_6_Do')}>{period[1]}"
        f"</{t('P_6_Do')}></{t('OkresFa')}>"
        if period
        else (f"<{t('P_6')}>{sale}</{t('P_6')}>" if sale else "")
    )
    default_payment = (
        f"<{t('Platnosc')}><{t('TerminPlatnosci')}><{t('Termin')}>2027-01-05</{t('Termin')}>"
        f"</{t('TerminPlatnosci')}><{t('FormaPlatnosci')}>6</{t('FormaPlatnosci')}>"
        f"<{t('RachunekBankowy')}><{t('NrRB')}>{'0' * 26}</{t('NrRB')}></{t('RachunekBankowy')}>"
        f"</{t('Platnosc')}>"
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<Faktura {declarations}>"
        f'<{t("Naglowek")}><{t("KodFormularza")} kodSystemowy="FA (3)" wersjaSchemy="1-0E">FA'
        f"</{t('KodFormularza')}><{t('WariantFormularza')}>3</{t('WariantFormularza')}>"
        f"<{t('DataWytworzeniaFa')}>2026-12-05T10:00:00Z</{t('DataWytworzeniaFa')}></{t('Naglowek')}>"
        f"<{t('Podmiot1')}><{t('DaneIdentyfikacyjne')}><{t('NIP')}>{seller}</{t('NIP')}>"
        f"<{t('Nazwa')}>{seller_name}</{t('Nazwa')}></{t('DaneIdentyfikacyjne')}><{t('Adres')}>"
        f"<{t('KodKraju')}>PL</{t('KodKraju')}><{t('AdresL1')}>ul. Dostawcy 5, 00-003 Miasto"
        f"</{t('AdresL1')}></{t('Adres')}></{t('Podmiot1')}>"
        f"<{t('Podmiot2')}><{t('DaneIdentyfikacyjne')}><{t('NIP')}>{buyer}</{t('NIP')}>"
        f"<{t('Nazwa')}>Jan Przykładowy</{t('Nazwa')}></{t('DaneIdentyfikacyjne')}><{t('Adres')}>"
        f"<{t('KodKraju')}>PL</{t('KodKraju')}><{t('AdresL1')}>ul. Przykładowa 1</{t('AdresL1')}>"
        f"</{t('Adres')}><{t('JST')}>2</{t('JST')}><{t('GV')}>2</{t('GV')}></{t('Podmiot2')}>"
        f"<{t('Fa')}><{t('KodWaluty')}>{currency}</{t('KodWaluty')}><{t('P_1')}>{issue_date}</{t('P_1')}>"
        f"<{t('P_2')}>{number}</{t('P_2')}>{sale_part}{totals}<{t('P_15')}>{gross}</{t('P_15')}>"
        f"{annotations}<{t('RodzajFaktury')}>{kind}</{t('RodzajFaktury')}>"
        f"{lines if lines is not None else default_lines}{settlement}"
        f"{payment if payment is not None else default_payment}</{t('Fa')}></Faktura>"
    )
    return xml.encode("utf-8")

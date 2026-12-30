"""Offline-tester för OMXS30-katalogen."""
from scripts.omxs30 import OMXS30

EXPECTED_TICKERS = set(
    "ABB ADDT-B ALFA ASSA-B AZN ATCO-A BOL EPI-A EQT ERIC-B ESSITY-B EVO HM-B HEXA-B "
    "INDU-C INVE-B NIBE-B NDA-SE SAAB-B SAND SEB-A SKA-B SKFVER-B SKF-B SCA-B SHB-A "
    "SWED-A SOBI TEL2-B TELIA VOLV-B".split()
)


def test_contains_exactly_the_31_index_securities() -> None:
    tickers = [company.ticker for company in OMXS30]
    assert len(tickers) == 31
    assert set(tickers) == EXPECTED_TICKERS


def test_yahoo_symbol_is_the_ticker_on_stockholm() -> None:
    for company in OMXS30:
        assert company.yahoo_symbol == f"{company.ticker}.ST"


def test_every_company_has_name_sector_and_issuer() -> None:
    for company in OMXS30:
        assert company.name and company.sector and company.nasdaq_company


def test_issuer_strings_are_unique() -> None:
    # Annars skulle två tickers få samma bolags rapport.
    assert len({company.nasdaq_company for company in OMXS30}) == len(OMXS30)


def test_irregular_issuer_strings_are_kept_verbatim() -> None:
    issuers = {company.ticker: company.nasdaq_company for company in OMXS30}
    assert issuers["ASSA-B"] == "ASSA ABLOY  AB"  # två mellanslag
    assert issuers["ERIC-B"] == "Ericsson, Telefonab. L M"
    assert issuers["HM-B"] == "Hennes & Mauritz AB, H & M"
    assert issuers["VOLV-B"] == "Volvo, AB"


def test_only_abb_and_astrazeneca_prefer_english() -> None:
    assert {c.ticker for c in OMXS30 if c.prefer_english} == {"ABB", "AZN"}

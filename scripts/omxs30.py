"""OMXS30-katalogen: de värdepapper som Thesis bevakar.

31 rader: SKF Vertevo (`SKFVER-B`) knoppades av från SKF och noterades
2026-12-01. SOBI har ersatt Lifco i indexet.

`nasdaq_company` måste vara EXAKT den emittentsträng som Nasdaqs nyhets-API
använder, inklusive egenheter som dubbla mellanslag i "ASSA ABLOY  AB".
Strängarna är kontrollerade mot API:t 2026-12-30.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Omxs30Company:
    ticker: str
    name: str
    sector: str
    nasdaq_company: str
    yahoo_symbol: str
    # True när bara den engelska PDF:en är den fullständiga rapporten.
    prefer_english: bool = False


OMXS30: tuple[Omxs30Company, ...] = (
    Omxs30Company("ABB", "ABB", "Industri", "ABB Ltd", "ABB.ST", prefer_english=True),
    Omxs30Company("ADDT-B", "Addtech AB", "Industri", "Addtech AB", "ADDT-B.ST"),
    Omxs30Company("ALFA", "Alfa Laval AB", "Industri", "Alfa Laval AB", "ALFA.ST"),
    Omxs30Company("ASSA-B", "ASSA ABLOY AB", "Industri", "ASSA ABLOY  AB", "ASSA-B.ST"),
    Omxs30Company(
        "AZN", "AstraZeneca", "Hälsovård", "AstraZeneca PLC", "AZN.ST", prefer_english=True
    ),
    Omxs30Company("ATCO-A", "Atlas Copco AB", "Industri", "Atlas Copco AB", "ATCO-A.ST"),
    Omxs30Company("BOL", "Boliden AB", "Råvaror", "Boliden AB", "BOL.ST"),
    Omxs30Company("EPI-A", "Epiroc AB", "Industri", "Epiroc Aktiebolag", "EPI-A.ST"),
    Omxs30Company("EQT", "EQT AB", "Finans", "EQT AB", "EQT.ST"),
    Omxs30Company("ERIC-B", "Ericsson", "Telekom", "Ericsson, Telefonab. L M", "ERIC-B.ST"),
    Omxs30Company("ESSITY-B", "Essity AB", "Dagligvaror", "Essity AB", "ESSITY-B.ST"),
    Omxs30Company("EVO", "Evolution AB", "Spelutveckling", "Evolution AB", "EVO.ST"),
    Omxs30Company("HM-B", "H&M", "Sällanköpsvaror", "Hennes & Mauritz AB, H & M", "HM-B.ST"),
    Omxs30Company("HEXA-B", "Hexagon AB", "Teknik", "Hexagon AB", "HEXA-B.ST"),
    Omxs30Company("INDU-C", "Industrivärden AB", "Finans", "Industrivärden, AB", "INDU-C.ST"),
    Omxs30Company("INVE-B", "Investor AB", "Finans", "Investor AB", "INVE-B.ST"),
    Omxs30Company("NIBE-B", "NIBE Industrier AB", "Industri", "NIBE Industrier AB", "NIBE-B.ST"),
    Omxs30Company("NDA-SE", "Nordea", "Finans", "Nordea Bank Abp", "NDA-SE.ST"),
    Omxs30Company("SAAB-B", "Saab AB", "Industri", "SAAB AB", "SAAB-B.ST"),
    Omxs30Company("SAND", "Sandvik AB", "Industri", "Sandvik AB", "SAND.ST"),
    Omxs30Company("SEB-A", "SEB", "Finans", "Skandinaviska Enskilda Banken AB", "SEB-A.ST"),
    Omxs30Company("SKA-B", "Skanska AB", "Industri", "Skanska AB", "SKA-B.ST"),
    Omxs30Company("SKFVER-B", "SKF Vertevo AB", "Industri", "SKF Vertevo AB", "SKFVER-B.ST"),
    Omxs30Company("SKF-B", "SKF", "Industri", "SKF, AB", "SKF-B.ST"),
    Omxs30Company("SCA-B", "SCA", "Råvaror", "Svenska Cellulosa AB SCA", "SCA-B.ST"),
    Omxs30Company("SHB-A", "Handelsbanken", "Finans", "Svenska Handelsbanken AB", "SHB-A.ST"),
    Omxs30Company("SWED-A", "Swedbank AB", "Finans", "Swedbank AB", "SWED-A.ST"),
    Omxs30Company("SOBI", "Sobi", "Hälsovård", "Swedish Orphan Biovitrum AB", "SOBI.ST"),
    Omxs30Company("TEL2-B", "Tele2 AB", "Telekom", "Tele2 AB", "TEL2-B.ST"),
    Omxs30Company("TELIA", "Telia Company AB", "Telekom", "Telia Company AB", "TELIA.ST"),
    Omxs30Company("VOLV-B", "Volvo AB", "Industri", "Volvo, AB", "VOLV-B.ST"),
)

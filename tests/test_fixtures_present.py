import json
from pathlib import Path

import pandas as pd
from lxml import etree

FIX = Path(__file__).parent.parent / "fixtures"


def test_fixtures_load():
    assert len(pd.read_csv(FIX / "etenders_sample.csv", encoding="cp1252", dtype=str)) == 200
    assert len(pd.read_csv(FIX / "cro_companies_sample.csv", dtype=str)) == 500
    assert len(list((FIX / "ted").glob("*.xml"))) == 5
    for path in (FIX / "ted").glob("*.xml"):
        etree.parse(str(path))
    pkg = json.loads((FIX / "fts_releases_sample.json").read_text(encoding="utf-8"))
    assert len(pkg["releases"]) == 3

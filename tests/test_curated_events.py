from scripts.seed_curated_events import CATALOGUE


def test_bonny_2026_curated_dates_and_official_artwork_are_explicit():
    events = {item["key"]: item for item in CATALOGUE}

    marathon = events["bonny-island-marathon-2026"]
    assert marathon["start"] == "2026-12-19T08:00:00+01:00"
    assert marathon["end"] == "2026-12-19T17:00:00+01:00"
    assert marathon["official"] is True
    assert marathon["poster"].startswith("https://")

    fiesta = events["discover-bonny-fiesta-2026"]
    assert fiesta["start"] == "2026-12-13T00:00:00+01:00"
    assert fiesta["end"] == "2026-12-22T23:59:00+01:00"
    assert fiesta["time_tbc"] is True
    assert "NGN 37,000" in fiesta["price_note"]
    assert fiesta["official"] is True
    assert len(fiesta["gallery"]) == 1

    shiloh = events["shiloh-2026-bonny"]
    assert shiloh["start"] == "2026-12-08T00:00:00+01:00"
    assert shiloh["end"] == "2026-12-13T23:59:00+01:00"
    assert shiloh["time_tbc"] is True
    assert shiloh["official"] is False
    assert shiloh["verified"] is False

    victor = events["victor-ikpeba-5-a-side-2026"]
    assert victor["start"] == "2026-12-10T00:00:00+01:00"
    assert victor["end"] == "2026-12-12T23:59:00+01:00"
    assert victor["time_tbc"] is True
    assert victor["official"] is False


def test_concluded_bonny_events_keep_their_actual_2026_dates():
    events = {item["key"]: item for item in CATALOGUE}

    assert events["bitis-2026"]["start"] == "2026-08-18T09:00:00+01:00"
    assert events["bitis-2026"]["end"] == "2026-08-20T17:00:00+01:00"

    assert events["bonny-kingdom-escape-2026"]["start"] == "2026-09-11T08:00:00+01:00"
    assert events["bonny-kingdom-escape-2026"]["end"] == "2026-09-13T18:00:00+01:00"

    riff = events["riff-2026"]
    assert riff["start"] == "2026-10-29T08:00:00+01:00"
    assert riff["end"] == "2026-11-01T17:00:00+01:00"
    assert riff["official"] is False
    assert "2023" in riff["credit"]

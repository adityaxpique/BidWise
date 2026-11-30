from bidwise.report.ical import deadlines_ics


def test_deadlines_ics_has_events_and_reminders():
    reqs = [
        {"threshold": {"type": "deadline", "datetime": "2027-02-25T12:00:00"}, "text": "Tenders due",
         "anchors": [{"doc": "ITT.pdf", "page": 1}], "context": {"quote": "Tenders must be received by 12:00 on 25 February 2027."}},
        {"threshold": {"type": "clarification_deadline", "datetime": "2027-02-19T17:00:00"}, "text": "Questions",
         "anchors": [{"doc": "ITT.pdf", "page": 1}]},
        {"threshold": {"type": "page_limit", "pages": 10}, "text": "x"},
    ]  # fmt: skip
    ics = deadlines_ics("synth-001", "Cloud Migration Services", reqs)
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    assert ics.count("BEGIN:VEVENT") == 2
    assert "DTSTART:20270225T120000" in ics and "DTSTART:20270219T170000" in ics
    assert ics.count("BEGIN:VALARM") == 4 and "TRIGGER:-P7D" in ics
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    assert deadlines_ics("a", "b", reqs) == deadlines_ics("a", "b", reqs)  # deterministic

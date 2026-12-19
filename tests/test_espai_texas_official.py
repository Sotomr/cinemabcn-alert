from datetime import datetime

import pytest

from scripts.espai_texas_official import parse_detail


@pytest.mark.parametrize(
    "dates,now,end,expected",
    [
        (
            ("28/03/26", "29/03/26"),
            "2026-03-28T00:00:00+01:00", "2026-03-30T00:00:00+02:00",
            ["2026-03-28T20:30:00+01:00", "2026-03-29T20:30:00+02:00"],
        ),
        (
            ("24/10/26", "25/10/26"),
            "2026-10-24T00:00:00+02:00", "2026-10-26T00:00:00+01:00",
            ["2026-10-24T20:30:00+02:00", "2026-10-25T20:30:00+01:00"],
        ),
    ],
)
def test_sessions_use_the_madrid_offset_on_each_side_of_dst(dates, now, end, expected):
    html = "<main><h1>Test</h1><p>/ <strong>DOB. CAT</strong></p>"
    for day in dates:
        html += f"""
        <div class="session">
          <span class="session-time font-small">{day}</span>
          <span class="session-time">20:30</span>
          <span class="session-time">20:30</span>
        </div>
        """
    film = parse_detail(
        html + "</main>", "Test", "https://espaitexas.cat/pelicula/test/",
        datetime.fromisoformat(now), datetime.fromisoformat(end),
    )
    assert [session["at"] for session in film["sessions"]] == expected
    assert all(session["language"] == "DOB. CAT" for session in film["sessions"])

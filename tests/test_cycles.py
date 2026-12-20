import pytest

from study_app import cycles as cy


def running(start=1000.0, minutes=25):
    return cy.new_cycle(1, start, minutes)


def test_no_pause_matches_plain_clock():
    c = running()
    assert cy.remaining_sec(c, now=1000 + 600) == 25 * 60 - 600
    assert cy.planned_end(c) == 1000 + 25 * 60
    assert cy.active_segments(c, 1000 + 600) == [(1000, 1600)]


def test_remaining_is_frozen_while_paused():
    c = running()
    cy.pause(c, 1000 + 600, "phone")
    left_then = cy.remaining_sec(c, now=1000 + 600)
    assert cy.remaining_sec(c, now=1000 + 5000) == left_then == 25 * 60 - 600


def test_resume_shifts_the_end_by_the_pause_length():
    c = running()
    cy.pause(c, 1600)
    cy.resume(c, 1600 + 300)
    assert cy.planned_end(c) == 1000 + 25 * 60 + 300
    assert cy.remaining_sec(c, now=1600 + 300) == 25 * 60 - 600


def test_segments_skip_pauses_and_clip():
    c = running()
    cy.pause(c, 1100)
    cy.resume(c, 1200)
    cy.pause(c, 1300)
    cy.resume(c, 1500)
    assert cy.active_segments(c, 1600) == [(1000, 1100), (1200, 1300), (1500, 1600)]
    assert cy.active_segments(c, 1600, cap_sec=150) == [(1000, 1100), (1200, 1250)]


def test_open_pause_ends_the_active_time():
    c = running()
    cy.pause(c, 1100)
    assert cy.active_segments(c, 5000) == [(1000, 1100)]
    assert cy.study_elapsed(c, 5000) == 100


def test_finished_cycle_study_seconds_exclude_pauses():
    c = running()
    cy.pause(c, 1100)
    cy.resume(c, 1400)
    c.update(end=cy.planned_end(c), break_start=2900, break_end=3200)
    assert cy.study_seconds(c) == 25 * 60
    assert cy.paused_seconds(c) == 300
    assert cy.break_seconds(c) == 300


def test_pause_errors():
    c = running()
    with pytest.raises(cy.PauseError):
        cy.resume(c, 1100)           # not paused
    cy.pause(c, 1100)
    with pytest.raises(cy.PauseError):
        cy.pause(c, 1200)            # already paused
    c2 = running()
    with pytest.raises(cy.PauseError):
        cy.pause(c2, 1000 + 25 * 60 + 1)   # time is up
    c3 = {**running(), "end": 2500}
    with pytest.raises(cy.PauseError):
        cy.pause(c3, 2600)           # break


def test_session_totals_include_paused_minutes():
    c = running()
    cy.pause(c, 1100)
    cy.resume(c, 1400)
    c.update(end=cy.planned_end(c), break_start=2900, break_end=3200, extra_study_sec=60)
    t = cy.session_totals([c])
    assert t["study_min"] == 26.0 and t["paused_min"] == 5.0 and t["break_min"] == 5.0

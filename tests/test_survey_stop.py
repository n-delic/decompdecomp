"""Reimport stops a running compiler survey instead of refusing: Settings starts one by itself."""

import threading

from decompnet import compiler
from decompnet.app.engine.compilers import CompilerMixin
from decompnet.app.filecompilers import FileCompilers
from decompnet.app.survey_runs import SurveyRuns


def survey_until_stopped(engine_or_files, started):
    """A survey that only ends when it's stopped, as a long one does between compiles."""
    def survey(slug, *args, log=None, check_cancel=None, **kwargs):
        check = check_cancel or log.check_cancel
        started.set()
        while True:
            check()
            threading.Event().wait(0.01)
    return survey


def test_pause_stops_the_rom_survey_and_starts_no_other_until_it_ends():
    class Engine:
        start_survey = CompilerMixin.start_survey

    engine, started = Engine(), threading.Event()
    engine.surveys, engine.survey_runs = {}, SurveyRuns()
    engine.survey_compilers = survey_until_stopped(engine, started)

    state = engine.start_survey("game")
    assert started.wait(5) and state["state"] == "running"
    with engine.survey_runs.pause("game"):
        assert state["state"] == "stopped"
        assert engine.start_survey("game")["state"] == "paused"  # the settings page polling during the reimport
    started.clear()
    assert engine.start_survey("game")["state"] == "running"
    assert started.wait(5)
    with engine.survey_runs.pause("game"):
        pass


def test_pause_stops_the_file_survey():
    started = threading.Event()
    files = FileCompilers(None)
    files.survey = survey_until_stopped(files, started)
    state = files.start_survey("game")
    assert started.wait(5)
    with files.survey_runs.pause("game"):
        assert state["state"] == "stopped"
        assert files.start_survey("game")["state"] == "paused"


def test_compiles_of_a_stopped_survey_are_cancelled():
    runs, started, seen = SurveyRuns(), threading.Event(), []

    def run(check):
        with compiler.cancellable(check):
            started.set()
            try:
                while True:
                    compiler._CANCEL_CHECK.get()()
                    threading.Event().wait(0.01)
            except Exception as error:  # noqa: BLE001
                seen.append(type(error).__name__)

    runs.start("game", run, "survey-test")
    assert started.wait(5)
    with runs.pause("game"):
        assert seen == ["SurveyStopped"]

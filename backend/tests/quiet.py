"""What keeps FrameTxt from doing anything by itself in a test: for the backend tests (conftest.py) and the browser
tests (browser_server.py)."""

QUIET = {
    "FRAMETXT_SYNC_HOURS": "0",
    "FRAMETXT_WORKERS": "0",  # tests run jobs themselves
    "FRAMETXT_UPDATE_CHECK": "0",  # never ask GitHub; test_about turns it back on
    "FRAMETXT_HEALTH_CHECK": "0",  # no half-hourly health check thread
    "FRAMETXT_RESTART": "0",  # going back to a backup never restarts the test run
}

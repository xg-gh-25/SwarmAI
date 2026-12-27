"""The pinned browser that HTML outputs were tried on (core/artifact_thumbs).

What is tested: the pin is the one ``test_artifact_thumbs.py::TestRealBrowser`` last passed on.
Those tests need the browser, which a CI runner does not have, so a new pin that no longer
honours a switch or a policy would otherwise stay green.

Method: one comparison with ``core.feature_map.runtime``'s pin; no browser, no file.
"""
from core.feature_map.runtime import PLAYWRIGHT_VERSION

TRIED_ON = "1.63.0"


def test_hostile_pages_were_tried_on_the_pinned_browser():
    assert PLAYWRIGHT_VERSION == TRIED_ON, (
        "the pinned browser changed. Install it (python -m core.feature_map.runtime), run "
        "tests/test_artifact_thumbs.py -k TestRealBrowser with nothing skipped (THUMBS_TEST_BROWSER "
        "names a runtime folder elsewhere), then set TRIED_ON to the new version")

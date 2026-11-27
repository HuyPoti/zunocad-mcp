"""Live / auto-skipping integration tests for Photron Zuno RAPID CAD (`zwDrawCAD.Application`).

When run on a Windows machine with Zuno CAD installed and licensed, this suite verifies
live TLB probing and COM driver connectivity. When Zuno CAD is not running/installed,
it verifies the graceful fallback catalog and skips live COM creation cleanly.
"""

from __future__ import annotations

import pytest

from mcp_zunocad.core.com_driver import ZunoCadDriver, convert_japanese_width
from mcp_zunocad.core.exceptions import ZunoCadConnectionError
from mcp_zunocad.core.sta_worker import run_in_sta_sync
from mcp_zunocad.core.tlb_inspector import get_known_tlb_catalog, probe_system_tlb


def test_tlb_catalog_and_system_probe_in_sta() -> None:
    """Verify `get_known_tlb_catalog` and `probe_system_tlb` always return complete interface specifications."""
    catalog = get_known_tlb_catalog()
    assert catalog["prog_id"] == "zwDrawCAD.Application"
    assert "IApplication" in catalog["interfaces"]
    assert "IDocument" in catalog["interfaces"]
    assert "IDataBase" in catalog["interfaces"]
    assert catalog["known_dispids"]["DOC_CLOSE"] == 2049
    assert catalog["known_dispids"]["DOC_SAVE"] == 2050
    assert catalog["known_dispids"]["DOC_SAVE_AS"] == 2051
    assert catalog["known_dispids"]["DOC_CHANGE_DATABASE"] == 2066

    probe = run_in_sta_sync(probe_system_tlb)
    assert probe["prog_id"] == "zwDrawCAD.Application"
    assert "catalog" in probe


def test_japanese_fullwidth_halfwidth_conversion() -> None:
    """Verify Full-width (Zenkaku) <-> Half-width (Hankaku) conversion used in Japanese CAD drawings."""
    fw = "ＡＢＣー１２３　テスト"
    hw = convert_japanese_width(fw, mode="to_halfwidth", ascii_only=True)
    assert hw == "ABCー123 テスト"

    back_fw = convert_japanese_width("ABC-123", mode="to_fullwidth")
    assert back_fw == "ＡＢＣ－１２３"


def test_live_zunocad_attach_or_graceful_skip() -> None:
    """Attempt to attach to a running `zwDrawCAD.Application` instance; skip if none is active."""
    driver = ZunoCadDriver()
    try:
        app = run_in_sta_sync(lambda: driver.connect(prefer_active=True, create_if_missing=False))
    except ZunoCadConnectionError:
        pytest.skip("No running instance of zwDrawCAD.Application on this host; skipping live CAD test.")
        return

    assert app is not None
    status = run_in_sta_sync(driver.get_status)
    assert status["connected"] is True
    assert status["prog_id"] == "zwDrawCAD.Application"

import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xeno_tabs_state import (
    clamp_reorder_target,
    compute_drop_indicator_x,
    compute_insert_index,
    compute_locked_top_tab_widths,
    next_active_after_close,
    reconcile_tab_ops,
    should_trigger_middle_close,
)


def test_next_active_after_close_preserves_active_tab():
    # Closing a tab to the LEFT shifts active index down by 1 (stays on same tab).
    assert next_active_after_close(active_idx=3, closed_idx=1, remaining_count=4) == 2
    assert next_active_after_close(active_idx=1, closed_idx=0, remaining_count=1) == 0
    # Closing the ACTIVE tab focuses the tab that slid into its slot (or new last).
    assert next_active_after_close(active_idx=2, closed_idx=2, remaining_count=4) == 2
    assert next_active_after_close(active_idx=3, closed_idx=3, remaining_count=3) == 2
    # Closing a tab to the RIGHT keeps active index unchanged.
    assert next_active_after_close(active_idx=1, closed_idx=3, remaining_count=4) == 1
    assert next_active_after_close(active_idx=0, closed_idx=0, remaining_count=0) == 0


def test_compute_insert_index_respects_pinned_and_adjacent():
    tabs = [
        {"id": 1, "pinned": True},
        {"id": 2, "pinned": True},
        {"id": 3, "pinned": False},
        {"id": 4, "pinned": False},
    ]
    assert compute_insert_index(tabs, active_idx=2, adjacent=True) == 3
    # Opening adjacent from a pinned tab inserts right AFTER pinned block.
    assert compute_insert_index(tabs, active_idx=0, adjacent=True) == 2
    assert compute_insert_index(tabs, active_idx=1, adjacent=False) == 4
    assert compute_insert_index([], active_idx=0, adjacent=True) == 0


def test_clamp_reorder_target_enforces_pinned_boundary():
    tabs = [
        {"id": 1, "pinned": True},
        {"id": 2, "pinned": True},
        {"id": 3, "pinned": False},
        {"id": 4, "pinned": False},
        {"id": 5, "pinned": False},
    ]
    # Pinned tab cannot move past index 1.
    assert clamp_reorder_target(tabs, src_idx=0, dst_idx=4) == 1
    assert clamp_reorder_target(tabs, src_idx=1, dst_idx=0) == 0
    # Normal tab cannot cross into pinned region [0, 1].
    assert clamp_reorder_target(tabs, src_idx=3, dst_idx=0) == 2
    assert clamp_reorder_target(tabs, src_idx=2, dst_idx=4) == 4


def test_reconcile_tab_ops_minimal_delta():
    diff_same = reconcile_tab_ops([1, 2, 3], [1, 2, 3])
    assert diff_same == {"remove_ids": [], "add_ids": [], "kept_ids": [1, 2, 3], "order_changed": False}

    diff_add = reconcile_tab_ops([1, 2, 3], [1, 4, 2, 3])
    assert diff_add["remove_ids"] == []
    assert diff_add["add_ids"] == [4]
    assert diff_add["kept_ids"] == [1, 2, 3]
    assert diff_add["order_changed"] is True

    diff_rem = reconcile_tab_ops([1, 2, 3], [1, 3])
    assert diff_rem["remove_ids"] == [2]
    assert diff_rem["add_ids"] == []
    assert diff_rem["kept_ids"] == [1, 3]
    assert diff_rem["order_changed"] is True

    diff_swap = reconcile_tab_ops([1, 2, 3], [1, 3, 2])
    assert diff_swap["remove_ids"] == []
    assert diff_swap["add_ids"] == []
    assert diff_swap["order_changed"] is True


def test_compute_locked_top_tab_widths_holds_width_during_close():
    tabs = [{"pinned": True}, {"pinned": False}, {"pinned": False}, {"pinned": False}]
    unlocked = compute_locked_top_tab_widths(500, tabs, locked_normal_w=None, min_w=92, max_w=216, pin_w=58, gap=3)
    assert unlocked["widths"][0] == 58
    locked_w = unlocked["normal_width"]
    assert 92 <= locked_w <= 216

    # After closing 1 tab, width stays locked at locked_w instead of expanding immediately.
    after_close = compute_locked_top_tab_widths(500, tabs[:-1], locked_normal_w=locked_w, min_w=92, max_w=216, pin_w=58, gap=3)
    assert after_close["widths"][1:] == [locked_w, locked_w]
    assert after_close["widths"][0] == 58


def test_should_trigger_middle_close_semantics():
    assert should_trigger_middle_close(10, 10, True, 2) is True
    assert should_trigger_middle_close(10, 10, True, 1) is False  # keep last tab
    assert should_trigger_middle_close(10, 10, False, 3) is False  # dragged outside
    assert should_trigger_middle_close(10, 11, True, 3) is False  # released on different tab
    assert should_trigger_middle_close(None, 10, True, 3) is False


def test_compute_drop_indicator_x():
    assert compute_drop_indicator_x([58, 120, 120], target_idx=0, gap=3, scroll_offset=0) == 0
    assert compute_drop_indicator_x([58, 120, 120], target_idx=1, gap=3, scroll_offset=0) == 59
    assert compute_drop_indicator_x([58, 120, 120], target_idx=2, gap=3, scroll_offset=10) == 172


def test_native_host_uses_incremental_tabs_and_no_full_rebuild():
    host_path = os.path.join(ROOT, "xeno_native_host.py")
    with open(host_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    tree = ast.parse(src, filename=host_path)
    refresh_fn = next(
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "refresh_sidebar_tabs"
    )
    refresh_src = ast.get_source_segment(src, refresh_fn) or ""
    assert "_clear_and_dispose(sidebar_tabs_panel)" not in refresh_src
    assert "_clear_and_dispose(top_tabs_host)" not in refresh_src
    assert "reconcile_tab_ops" in refresh_src
    assert "IsDocumentPlayingAudioChanged" in src
    assert "should_trigger_middle_close" in src
    assert "next_active_after_close" in src
    assert "_fav_bmp_cache" in src and "OrderedDict" in src


def test_hub_html_tabs_incremental_and_auxclick():
    browser_path = os.path.join(ROOT, "xeno_browser.py")
    with open(browser_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    assert 'tabsRow.querySelectorAll(".tab").forEach((el) => el.remove())' not in src
    assert "const tabEls = new Map();" in src
    assert 'addEventListener("auxclick"' in src
    assert "closeTabById" in src
    assert "openUrlInTab" in src


def test_native_host_bitmap_lifetime_safety():
    host_path = os.path.join(ROOT, "xeno_native_host.py")
    with open(host_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    tree = ast.parse(src, filename=host_path)
    lines = src.splitlines(keepends=True)
    target_names = {"_png_to_bmp", "_fav_cache_put", "_fetch_favicon_async", "_on_closing", "_on_closed"}
    fns = {
        n.name: "".join(lines[n.lineno - 1 : (n.end_lineno or n.lineno)])
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name in target_names
    }

    png_src = fns["_png_to_bmp"]
    assert "Bitmap(tmp)" in png_src
    assert "tmp.Dispose()" in png_src
    assert "ms.Dispose()" in png_src
    assert "finally:" in png_src

    put_src = fns["_fav_cache_put"]
    assert "old.Dispose()" not in put_src
    assert "ev_bmp.Dispose()" not in put_src
    assert "_retired_bmps.append" in put_src
    assert "_fav_inflight" in fns["_fetch_favicon_async"]

    closing_src = fns["_on_closing"]
    assert "_fav_bmp_cache.values()" not in closing_src
    assert "_vec_bmp_cache.values()" not in closing_src

    closed_src = fns["_on_closed"]
    assert "_fav_bmp_cache.values()" in closed_src
    assert "_vec_bmp_cache.values()" in closed_src
    assert "_retired_bmps" in closed_src
    assert "form.FormClosed += _on_closed" in src

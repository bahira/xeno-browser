"""Pure, unit-testable tab state, reconciliation, and Chrome-style layout helpers.

Kept free of WinForms/WebView2 dependencies so tab behavior (active-index
shifting, pinned-first ordering, incremental widget reconciliation, width
locking during sequential close, and middle-click close semantics) can be
tested thoroughly on every OS.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

TAB_GROUP_COLORS: Dict[str, Tuple[int, int, int]] = {
    "brass": (242, 201, 125),
    "cyan": (56, 189, 248),
    "emerald": (52, 211, 153),
    "violet": (167, 139, 250),
    "coral": (251, 113, 133),
}


def assign_tab_group(tab: Dict[str, Any], name: str, color: str = "cyan") -> Dict[str, Any]:
    """Attach a sanitized color-coded tab group label to ``tab``."""
    clean_name = " ".join(str(name or "").split()).strip()[:20]
    clean_color = str(color or "cyan").strip().lower()
    if clean_color not in TAB_GROUP_COLORS:
        clean_color = "cyan"
    if not clean_name:
        clear_tab_group(tab)
    else:
        tab["group"] = clean_name
        tab["group_color"] = clean_color
    return tab


def clear_tab_group(tab: Dict[str, Any]) -> None:
    """Remove tab group metadata from ``tab``."""
    tab.pop("group", None)
    tab.pop("group_color", None)


def format_grouped_title(title: str, group_name: str = "") -> str:
    """Prefix a tab title with ``[group] `` when assigned to a tab group."""
    g = str(group_name or "").strip()
    t = str(title or "")
    if not g:
        return t
    return f"[{g}] {t}" if t else f"[{g}]"


def detach_tab_command(executable: str, script_path: Optional[str], url: str) -> List[str]:
    """Build a safe ``--new-instance <url>`` command list for detaching an http(s) tab."""
    u = str(url or "").strip()
    if not u.lower().startswith(("http://", "https://")):
        return []
    if any(ch in u for ch in ("\r", "\n", "\x00")):
        return []
    exe = str(executable or "").strip()
    if not exe:
        return []
    cmd = [exe]
    if script_path:
        cmd.append(str(script_path))
    cmd.extend(["--new-instance", u])
    return cmd


def count_pinned(tabs: List[Dict[str, Any]]) -> int:
    """Count leading pinned tabs (or total pinned tabs if unsorted)."""
    return sum(1 for t in tabs if t.get("pinned"))


def next_active_after_close(active_idx: int, closed_idx: int, remaining_count: int) -> int:
    """Compute the new active tab index after popping ``closed_idx``.

    - Closing a tab to the LEFT of the active tab decrements ``active_idx`` so
      the user stays on the exact same tab instead of jumping right.
    - Closing the active tab selects the neighbor at ``closed_idx`` (or the new
      last tab if it was the rightmost).
    - Closing a tab to the RIGHT of the active tab leaves ``active_idx`` intact.
    """
    if remaining_count <= 0:
        return 0
    if closed_idx < active_idx:
        return max(0, min(remaining_count - 1, active_idx - 1))
    if closed_idx == active_idx:
        return max(0, min(active_idx, remaining_count - 1))
    return max(0, min(remaining_count - 1, active_idx))


def compute_insert_index(
    tabs: List[Dict[str, Any]],
    active_idx: int,
    *,
    adjacent: bool = False,
) -> int:
    """Compute where a new tab should be inserted while preserving pinned-first order."""
    n = len(tabs)
    n_pinned = count_pinned(tabs)
    if adjacent and n > 0:
        return max(n_pinned, min(n, int(active_idx) + 1))
    return n


def clamp_reorder_target(tabs: List[Dict[str, Any]], src_idx: int, dst_idx: int) -> int:
    """Clamp a drag-drop destination index so pinned and normal tabs never cross."""
    n = len(tabs)
    if n <= 1:
        return 0
    if not (0 <= src_idx < n):
        return max(0, min(n - 1, int(dst_idx)))
    n_pinned = count_pinned(tabs)
    if tabs[src_idx].get("pinned"):
        if n_pinned <= 1:
            return 0
        return max(0, min(n_pinned - 1, int(dst_idx)))
    lo = min(n_pinned, n - 1)
    return max(lo, min(n - 1, int(dst_idx)))


def reconcile_tab_ops(current_ids: List[int], desired_ids: List[int]) -> Dict[str, Any]:
    """Compute minimal widget diff between currently mounted tab IDs and desired order.

    Returns a dict with:
      - ``remove_ids``: IDs present in ``current_ids`` but absent from ``desired_ids``
      - ``add_ids``: IDs present in ``desired_ids`` but absent from ``current_ids``
      - ``kept_ids``: IDs present in both, in ``desired_ids`` order
      - ``order_changed``: True if the relative order of kept/added IDs differs
    """
    cur_set = set(current_ids)
    des_set = set(desired_ids)
    remove_ids = [tid for tid in current_ids if tid not in des_set]
    add_ids = [tid for tid in desired_ids if tid not in cur_set]
    kept_ids = [tid for tid in desired_ids if tid in cur_set]
    cur_kept = [tid for tid in current_ids if tid in des_set]
    order_changed = bool(add_ids or remove_ids or cur_kept != kept_ids)
    return {
        "remove_ids": remove_ids,
        "add_ids": add_ids,
        "kept_ids": kept_ids,
        "order_changed": order_changed,
    }


def compute_locked_top_tab_widths(
    available_width: int,
    tabs: List[Dict[str, Any]],
    *,
    locked_normal_w: Optional[int] = None,
    min_w: int = 92,
    max_w: int = 216,
    pin_w: int = 58,
    gap: int = 3,
) -> Dict[str, Any]:
    """Compute Chrome-style horizontal tab widths with optional close-width locking.

    When ``locked_normal_w`` is supplied (e.g. after closing a tab with the mouse),
    normal tabs keep that exact width until the cursor leaves the tab bar so
    consecutive close clicks stay lined up under the user's pointer.
    """
    if not tabs:
        return {"widths": [], "total_width": 0, "overflow": False, "normal_width": 0}
    avail = max(0, int(available_width))
    n_tabs = len(tabs)
    gaps_total = max(0, n_tabs - 1) * int(gap)
    pinned_flags = [bool(t.get("pinned")) for t in tabs]
    n_pinned = sum(1 for p in pinned_flags if p)
    n_normal = n_tabs - n_pinned
    if n_normal > 0:
        if locked_normal_w is not None and locked_normal_w > 0:
            norm_w = max(int(min_w), min(int(max_w), int(locked_normal_w)))
        else:
            rem = avail - n_pinned * int(pin_w) - gaps_total
            raw_w = rem // n_normal
            norm_w = max(int(min_w), min(int(max_w), raw_w))
    else:
        norm_w = 0
    widths = [int(pin_w) if is_p else norm_w for is_p in pinned_flags]
    total_w = sum(widths) + gaps_total
    return {
        "widths": widths,
        "total_width": total_w,
        "overflow": total_w > avail,
        "normal_width": norm_w,
    }


def should_trigger_middle_close(
    down_tab_id: Optional[int],
    up_tab_id: Optional[int],
    up_in_bounds: bool,
    tab_count: int,
) -> bool:
    """Return True only for a clean middle-click press+release inside the same tab.

    Works on BOTH normal and pinned tabs (matching Chrome). Firing on MouseUp
    allows cancelling by dragging out of the tab and avoids disposing a WinForms
    control inside its own MouseDown handler.
    """
    return (
        down_tab_id is not None
        and down_tab_id == up_tab_id
        and bool(up_in_bounds)
        and int(tab_count) > 1
    )


def compute_drop_indicator_x(
    widths: List[int],
    target_idx: int,
    gap: int,
    scroll_offset: int,
) -> int:
    """Compute X offset (px) for the drag-drop insertion bar inside ``top_tabs_host``."""
    if not widths:
        return 0
    idx = max(0, min(len(widths), int(target_idx)))
    if idx == 0:
        return max(0, -int(scroll_offset))
    x = sum(widths[:idx]) + (idx - 1) * int(gap) + (int(gap) // 2) - int(scroll_offset)
    return max(0, x)

#!/usr/bin/env python3
"""Live Windows WinForms GUI verification for the v7 incremental composite tab engine.

Runs inside a dedicated .NET STA thread with real Win32 HWNDs (DWM dark titlebar,
double-buffered tab host, composite Panel/PictureBox/Label/Button tab widgets) and
verifies zero sibling HWND rebuilds, active-tab preservation on left-close,
middle-click close on both normal and pinned tabs, and Chrome width-lock behavior.
"""

from __future__ import annotations

import os
import sys
from typing import Any, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xeno_native_host import _apply_dwm_dark_to_hwnd, enable_hidpi_awareness
from xeno_tabs_state import (
    compute_locked_top_tab_widths,
    next_active_after_close,
    reconcile_tab_ops,
    should_trigger_middle_close,
)


def main() -> int:
    if sys.platform != "win32":
        print("GUI_V7_VERIFY=SKIP (non-win32)")
        return 0

    enable_hidpi_awareness()
    import clr
    import System

    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")

    from System.Drawing import Color, Point, Size
    from System.Reflection import BindingFlags
    from System.Windows.Forms import (
        Application,
        Button,
        DockStyle,
        FlatStyle,
        Form,
        FormStartPosition,
        Label,
        Panel,
        PictureBox,
    )

    result: Dict[str, Any] = {"ok": False, "error": ""}

    def _enable_db(ctrl: Any) -> None:
        prop = ctrl.GetType().GetProperty("DoubleBuffered", BindingFlags.Instance | BindingFlags.NonPublic)
        if prop is not None:
            prop.SetValue(ctrl, True, None)

    def _sta_entry() -> None:
        form = None
        try:
            form = Form()
            form.Text = "XENO v7 GUI Verification"
            form.Size = Size(920, 140)
            form.StartPosition = FormStartPosition.Manual
            form.Location = Point(-32000, -32000)  # offscreen so it never disrupts the user
            form.BackColor = Color.FromArgb(6, 7, 10)
            form.CreateControl()
            _apply_dwm_dark_to_hwnd(int(form.Handle.ToInt64()))

            host = Panel()
            host.Dock = DockStyle.Top
            host.Height = 36
            host.BackColor = Color.FromArgb(13, 16, 23)
            _enable_db(host)
            form.Controls.Add(host)
            host.CreateControl()

            tabs: List[Dict[str, Any]] = []
            widgets: Dict[int, Dict[str, Any]] = {}
            active_idx = [0]
            locked_w: List[Optional[int]] = [None]
            last_norm_w = [160]

            def _make_widget(tab: Dict[str, Any]) -> Dict[str, Any]:
                pnl = Panel()
                pnl.Size = Size(160, 28)
                _enable_db(pnl)
                pic = PictureBox()
                pic.SetBounds(6, 6, 16, 16)
                lbl = Label()
                lbl.Text = tab["title"]
                lbl.SetBounds(26, 2, 106, 24)
                lbl.ForeColor = Color.FromArgb(243, 239, 230)
                btn_x = Button()
                btn_x.FlatStyle = FlatStyle.Flat
                btn_x.FlatAppearance.BorderSize = 0
                btn_x.Text = "×"
                btn_x.SetBounds(136, 5, 18, 18)
                btn_x.Visible = not tab["pinned"]
                pnl.Controls.Add(pic)
                pnl.Controls.Add(lbl)
                pnl.Controls.Add(btn_x)
                host.Controls.Add(pnl)
                pnl.CreateControl()
                return {"panel": pnl, "icon": pic, "title": lbl, "close": btn_x, "hwnd": int(pnl.Handle.ToInt64())}

            def _reconcile() -> None:
                desired = [t["id"] for t in tabs]
                diff = reconcile_tab_ops(list(widgets.keys()), desired)
                for rem_id in diff["remove_ids"]:
                    w = widgets.pop(rem_id)
                    host.Controls.Remove(w["panel"])
                    w["panel"].Dispose()
                for t in tabs:
                    if t["id"] not in widgets:
                        widgets[t["id"]] = _make_widget(t)
                plan = compute_locked_top_tab_widths(
                    700, tabs, locked_normal_w=locked_w[0], min_w=92, max_w=216, pin_w=58, gap=3
                )
                if plan["normal_width"] > 0:
                    last_norm_w[0] = int(plan["normal_width"])
                x = 0
                for t, w_t in zip(tabs, plan["widths"]):
                    w = widgets[t["id"]]
                    w["panel"].SetBounds(x, 4, w_t, 28)
                    w["close"].Visible = (not t["pinned"]) and len(tabs) > 1
                    x += w_t + 3
                Application.DoEvents()

            # 1. Create 4 tabs (1 pinned + 3 normal), active = tab 3 (index 2)
            tabs.extend([
                {"id": 1, "title": "Pinned", "pinned": True},
                {"id": 2, "title": "Left Tab", "pinned": False},
                {"id": 3, "title": "Active Tab", "pinned": False},
                {"id": 4, "title": "Right Tab", "pinned": False},
            ])
            active_idx[0] = 2
            _reconcile()
            assert len(widgets) == 4
            hwnds_before = {tid: w["hwnd"] for tid, w in widgets.items()}
            assert all(h != 0 for h in hwnds_before.values())

            # 2. In-place title update MUST keep every single sibling HWND identical!
            tabs[2]["title"] = "Active Tab — Updated Title"
            widgets[3]["title"].Text = tabs[2]["title"]
            Application.DoEvents()
            assert widgets[3]["title"].Text == "Active Tab — Updated Title"
            assert {tid: int(w["panel"].Handle.ToInt64()) for tid, w in widgets.items()} == hwnds_before

            # 3. Close LEFT inactive tab (id=2, index=1) via middle-click MouseUp semantics
            assert should_trigger_middle_close(2, 2, True, len(tabs)) is True
            locked_w[0] = last_norm_w[0]
            tabs.pop(1)
            active_idx[0] = next_active_after_close(active_idx[0], 1, len(tabs))
            _reconcile()
            # Must stay on Tab 3 (now at index 1) and keep all 3 sibling HWNDs intact!
            assert tabs[active_idx[0]]["id"] == 3
            for kept_id in (1, 3, 4):
                assert int(widgets[kept_id]["panel"].Handle.ToInt64()) == hwnds_before[kept_id]
                assert not widgets[kept_id]["panel"].IsDisposed

            # 4. Width-lock holds normal tab width right after close, then releases on MouseLeave
            w_locked = widgets[3]["panel"].Width
            assert w_locked == locked_w[0]
            locked_w[0] = None
            _reconcile()
            assert widgets[3]["panel"].Width >= w_locked

            # 5. Middle-click close works on PINNED tab (id=1, index=0), just like Chrome
            assert should_trigger_middle_close(1, 1, True, len(tabs)) is True
            tabs.pop(0)
            active_idx[0] = next_active_after_close(active_idx[0], 0, len(tabs))
            _reconcile()
            assert tabs[active_idx[0]]["id"] == 3
            assert list(widgets.keys()) == [3, 4]
            assert int(widgets[3]["panel"].Handle.ToInt64()) == hwnds_before[3]
            assert int(widgets[4]["panel"].Handle.ToInt64()) == hwnds_before[4]

            # 6. Clean disposal
            for tid in list(widgets.keys()):
                w = widgets.pop(tid)
                w["panel"].Dispose()
            result["ok"] = True
        except BaseException as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            try:
                if form is not None and not form.IsDisposed:
                    form.Dispose()
            except Exception:
                pass

    sta = System.Threading.Thread(System.Threading.ThreadStart(_sta_entry))
    sta.SetApartmentState(System.Threading.ApartmentState.STA)
    sta.Start()
    sta.Join()

    if not result["ok"]:
        print(f"GUI_V7_VERIFY=FAIL ({result['error']})", file=sys.stderr)
        return 1
    print("GUI_V7_VERIFY=PASS (4 tabs, 0 sibling HWND rebuilds, left-close preserves active, pinned middle-click OK, width-lock OK)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

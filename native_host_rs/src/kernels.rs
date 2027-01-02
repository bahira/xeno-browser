//! Safe Rust bindings over all 7 statically linked C99 XENO-Browser kernels.

use std::fmt;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct KernelError(pub &'static str);

impl fmt::Display for KernelError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.0)
    }
}

impl std::error::Error for KernelError {}

extern "C" {
    fn xl_layout_and_cull(
        heights: *const f32,
        margins: *const f32,
        y_top: *mut f32,
        y_bot: *mut f32,
        visible: *mut u8,
        n_blocks: usize,
        scroll_y: f32,
        view_h: f32,
    ) -> usize;

    fn xl_xvm_pick_victim(
        last_tick: *const f32,
        hits: *const f32,
        raw_kb: *const f32,
        n_slots: usize,
        now_tick: f32,
    ) -> usize;

    fn xl_html_shield_strip_bounded(
        html: *const u8,
        n: usize,
        out: *mut u8,
        out_cap: usize,
        blocked_out: *mut i32,
    ) -> usize;

    fn xl_url_is_blocked(url: *const u8, n: usize) -> i32;

    fn xl_dom_node_count(html: *const u8, n: usize) -> usize;
    fn xl_dom_dump(html: *const u8, n: usize, out: *mut u8, out_cap: usize) -> usize;

    fn xl_css_rule_count(css: *const u8, n: usize) -> usize;
    fn xl_css_match_style(
        css: *const u8,
        css_n: usize,
        tag: *const u8,
        tag_n: usize,
        elem_id: *const u8,
        id_n: usize,
        classes: *const u8,
        cls_n: usize,
        out: *mut u8,
        out_cap: usize,
    ) -> usize;

    fn xl_paint_boxes(
        fb: *mut u8,
        fb_w: u32,
        fb_h: u32,
        x: *const f32,
        y: *const f32,
        w: *const f32,
        h: *const f32,
        rgba: *const u32,
        n_boxes: usize,
    ) -> i32;

    fn xl_layout_collapse_margins(
        mt: *const f32,
        mb: *const f32,
        heights: *const f32,
        y_top: *mut f32,
        y_bot: *mut f32,
        n: usize,
    ) -> usize;

    fn xl_layout_paint_doc(
        html: *const u8,
        html_n: usize,
        css: *const u8,
        css_n: usize,
        fb: *mut u8,
        fb_w: u32,
        fb_h: u32,
        scroll_y: f32,
        visible_out: *mut usize,
    ) -> i32;

    fn xeno_media_bytes_bound(n: usize) -> usize;
    fn xeno_media_pack_bytes(src: *const u8, n: usize, dst: *mut u8, dst_cap: usize) -> usize;
    fn xeno_media_unpack_bytes(src: *const u8, src_len: usize, out: *mut u8, out_cap: usize) -> i32;
}

pub struct LayoutResult {
    pub y_top: Vec<f32>,
    pub y_bot: Vec<f32>,
    pub visible: Vec<u8>,
    pub visible_count: usize,
}

pub fn layout_and_cull(
    heights: &[f32],
    margins: &[f32],
    scroll_y: f32,
    view_h: f32,
) -> Result<LayoutResult, KernelError> {
    if heights.len() != margins.len() {
        return Err(KernelError("heights and margins length mismatch"));
    }
    let n = heights.len();
    let mut y_top = vec![0.0_f32; n];
    let mut y_bot = vec![0.0_f32; n];
    let mut visible = vec![0_u8; n];
    if n == 0 {
        return Ok(LayoutResult {
            y_top,
            y_bot,
            visible,
            visible_count: 0,
        });
    }
    let visible_count = unsafe {
        xl_layout_and_cull(
            heights.as_ptr(),
            margins.as_ptr(),
            y_top.as_mut_ptr(),
            y_bot.as_mut_ptr(),
            visible.as_mut_ptr(),
            n,
            scroll_y,
            view_h,
        )
    };
    Ok(LayoutResult {
        y_top,
        y_bot,
        visible,
        visible_count,
    })
}

pub fn xvm_pick_victim(
    last_tick: &[f32],
    hits: &[f32],
    raw_kb: &[f32],
    now_tick: f32,
) -> Option<usize> {
    let n = last_tick.len();
    if n == 0 || hits.len() != n || raw_kb.len() != n || !now_tick.is_finite() {
        return None;
    }
    let idx = unsafe { xl_xvm_pick_victim(last_tick.as_ptr(), hits.as_ptr(), raw_kb.as_ptr(), n, now_tick) };
    (idx < n).then_some(idx)
}

pub fn strip_html_bloat(html: &[u8]) -> Result<(Vec<u8>, i32), KernelError> {
    if html.is_empty() {
        return Ok((Vec::new(), 0));
    }
    let mut out = vec![0_u8; html.len()];
    let mut blocked = 0_i32;
    let written = unsafe {
        xl_html_shield_strip_bounded(
            html.as_ptr(),
            html.len(),
            out.as_mut_ptr(),
            out.len(),
            &mut blocked,
        )
    };
    out.truncate(written);
    Ok((out, blocked))
}

pub fn is_url_blocked(url: &str) -> bool {
    if url.is_empty() {
        return false;
    }
    unsafe { xl_url_is_blocked(url.as_ptr(), url.len()) == 1 }
}

pub fn dom_node_count(html: &[u8]) -> usize {
    if html.is_empty() {
        return 0;
    }
    unsafe { xl_dom_node_count(html.as_ptr(), html.len()) }
}

pub fn dom_dump(html: &[u8], cap: usize) -> Result<String, KernelError> {
    if html.is_empty() || cap == 0 {
        return Ok(String::new());
    }
    let mut out = vec![0_u8; cap];
    let written = unsafe { xl_dom_dump(html.as_ptr(), html.len(), out.as_mut_ptr(), out.len()) };
    if written == 0 {
        return Err(KernelError("xl_dom_dump overflow or empty output"));
    }
    out.truncate(written);
    String::from_utf8(out).map_err(|_| KernelError("xl_dom_dump returned invalid UTF-8"))
}

pub fn css_rule_count(css: &[u8]) -> usize {
    if css.is_empty() {
        return 0;
    }
    unsafe { xl_css_rule_count(css.as_ptr(), css.len()) }
}

pub fn css_match_style(
    css: &[u8],
    tag: &str,
    elem_id: &str,
    classes: &str,
) -> Result<String, KernelError> {
    if css.is_empty() {
        return Ok(String::new());
    }
    let mut out = vec![0_u8; 4096];
    let written = unsafe {
        xl_css_match_style(
            css.as_ptr(),
            css.len(),
            tag.as_ptr(),
            tag.len(),
            elem_id.as_ptr(),
            elem_id.len(),
            classes.as_ptr(),
            classes.len(),
            out.as_mut_ptr(),
            out.len(),
        )
    };
    out.truncate(written);
    String::from_utf8(out).map_err(|_| KernelError("xl_css_match_style returned invalid UTF-8"))
}

#[allow(clippy::too_many_arguments)]
pub fn paint_boxes(
    fb: &mut [u8],
    fb_w: u32,
    fb_h: u32,
    x: &[f32],
    y: &[f32],
    w: &[f32],
    h: &[f32],
    rgba: &[u32],
) -> Result<i32, KernelError> {
    let expected = (fb_w as usize)
        .checked_mul(fb_h as usize)
        .and_then(|px| px.checked_mul(4))
        .ok_or(KernelError("framebuffer dimension overflow"))?;
    if fb.len() < expected {
        return Err(KernelError("framebuffer slice too small"));
    }
    let n = x.len();
    if y.len() != n || w.len() != n || h.len() != n || rgba.len() != n {
        return Err(KernelError("paint geometry slice length mismatch"));
    }
    if n == 0 {
        return Ok(0);
    }
    let painted = unsafe {
        xl_paint_boxes(
            fb.as_mut_ptr(),
            fb_w,
            fb_h,
            x.as_ptr(),
            y.as_ptr(),
            w.as_ptr(),
            h.as_ptr(),
            rgba.as_ptr(),
            n,
        )
    };
    Ok(painted)
}

#[allow(dead_code)]
pub fn layout_collapse_margins(
    mt: &[f32],
    mb: &[f32],
    heights: &[f32],
) -> Result<(Vec<f32>, Vec<f32>), KernelError> {
    let n = heights.len();
    if mt.len() != n || mb.len() != n {
        return Err(KernelError("margin slice length mismatch"));
    }
    let mut y_top = vec![0.0_f32; n];
    let mut y_bot = vec![0.0_f32; n];
    if n == 0 {
        return Ok((y_top, y_bot));
    }
    unsafe {
        xl_layout_collapse_margins(
            mt.as_ptr(),
            mb.as_ptr(),
            heights.as_ptr(),
            y_top.as_mut_ptr(),
            y_bot.as_mut_ptr(),
            n,
        );
    }
    Ok((y_top, y_bot))
}

#[allow(clippy::too_many_arguments)]
pub fn layout_paint_doc(
    html: &[u8],
    css: &[u8],
    fb: &mut [u8],
    fb_w: u32,
    fb_h: u32,
    scroll_y: f32,
) -> Result<(i32, usize), KernelError> {
    let expected = (fb_w as usize)
        .checked_mul(fb_h as usize)
        .and_then(|px| px.checked_mul(4))
        .ok_or(KernelError("framebuffer dimension overflow"))?;
    if fb.len() < expected {
        return Err(KernelError("framebuffer slice too small"));
    }
    let mut vis = 0_usize;
    let painted = unsafe {
        xl_layout_paint_doc(
            html.as_ptr(),
            html.len(),
            if css.is_empty() { std::ptr::null() } else { css.as_ptr() },
            css.len(),
            fb.as_mut_ptr(),
            fb_w,
            fb_h,
            scroll_y,
            &mut vis,
        )
    };
    Ok((painted, vis))
}

pub fn pack_bytes(input: &[u8]) -> Result<Vec<u8>, KernelError> {
    let bound = unsafe { xeno_media_bytes_bound(input.len()) };
    if bound == 0 {
        return Err(KernelError("xeno_media_bytes_bound returned 0"));
    }
    let mut dst = vec![0_u8; bound];
    let n = unsafe { xeno_media_pack_bytes(input.as_ptr(), input.len(), dst.as_mut_ptr(), dst.len()) };
    if n == 0 {
        return Err(KernelError("xeno_media_pack_bytes failed"));
    }
    dst.truncate(n);
    Ok(dst)
}

pub fn unpack_bytes(packed: &[u8], expected_len: usize) -> Result<Vec<u8>, KernelError> {
    let mut out = vec![0_u8; expected_len];
    let rc = unsafe {
        xeno_media_unpack_bytes(packed.as_ptr(), packed.len(), out.as_mut_ptr(), out.len())
    };
    if rc != 0 {
        return Err(KernelError("xeno_media_unpack_bytes CRC/decode failure"));
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn layout_and_cull_counts_visible_blocks() {
        let h = [50.0_f32; 10];
        let m = [10.0_f32; 10];
        let res = layout_and_cull(&h, &m, 0.0, 100.0).unwrap();
        assert_eq!(res.visible_count, 2);
        assert_eq!(&res.visible[..3], &[1, 1, 0]);
        assert!((res.y_bot[0] - 50.0).abs() < f32::EPSILON);
    }

    #[test]
    fn html_shield_and_url_filter_work() {
        let html = b"<script>evil()</script><p>hello</p>";
        let (clean, blocked) = strip_html_bloat(html).unwrap();
        assert_eq!(blocked, 1);
        assert_eq!(&clean, b"<p>hello</p>");
        assert!(is_url_blocked("https://doubleclick.net/pixel"));
        assert!(!is_url_blocked("https://github.com/bahira/xeno"));
    }

    #[test]
    fn dom_and_css_kernels_roundtrip() {
        let html = b"<div><p>hi</p></div>";
        assert_eq!(dom_node_count(html), 2);
        let dumped = dom_dump(html, 512).unwrap();
        assert!(dumped.contains("<p>"));

        let css = b"p { color: gray; margin: 4px !important; } #intro { color: gold; } .lead { margin: 12px; }";
        assert_eq!(css_rule_count(css), 3);
        let style = css_match_style(css, "p", "intro", "lead").unwrap();
        assert!(style.contains("color: gold"));
        assert!(style.contains("margin: 4px"));
    }

    #[test]
    fn paint_and_xbin_media_roundtrip() {
        let mut fb = vec![0_u8; 8 * 8 * 4];
        let painted = paint_boxes(&mut fb, 8, 8, &[0.0], &[0.0], &[4.0], &[4.0], &[0xFF112233]).unwrap();
        assert_eq!(painted, 1);
        assert_eq!(&fb[0..4], &[0x11, 0x22, 0x33, 0xFF]);

        let raw = b"XENO-Browser Rust + static C99 kernels!!".repeat(32);
        let packed = pack_bytes(&raw).unwrap();
        let unpacked = unpack_bytes(&packed, raw.len()).unwrap();
        assert_eq!(unpacked, raw);
    }

    #[test]
    fn p2_layout_and_paint_doc_work() {
        let (yt, yb) = layout_collapse_margins(&[10.0, 12.0], &[24.0, 8.0], &[30.0, 20.0]).unwrap();
        assert!((yt[0] - 10.0).abs() < f32::EPSILON);
        assert!((yb[0] - 40.0).abs() < f32::EPSILON);
        assert!((yt[1] - 64.0).abs() < f32::EPSILON);

        let html = b"<body><div style='width:120px;height:40px;background:#f2c97d;'></div></body>";
        let mut fb = vec![0_u8; 200 * 120 * 4];
        let (painted, vis) = layout_paint_doc(html, b"", &mut fb, 200, 120, 0.0).unwrap();
        assert_eq!(vis, 2);
        assert_eq!(painted, 2);
        let off = (20 * 200 + 30) * 4;
        assert_eq!(&fb[off..off + 4], &[0xF2, 0xC9, 0x7D, 0xFF]);
    }
}

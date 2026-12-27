//! Chrome-grade TabStrip state & hit-testing in pure Rust.

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Tab {
    pub id: u64,
    pub title: String,
    pub url: String,
    pub pinned: bool,
    pub muted: bool,
    pub playing_audio: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TabHit {
    None,
    Select(usize),
    Close(usize),
    NewTab,
}

#[derive(Debug, Clone)]
pub struct TabStrip {
    tabs: Vec<Tab>,
    active_idx: usize,
    next_id: u64,
    locked_normal_w: Option<i32>,
    last_normal_w: i32,
    mid_down_id: Option<u64>,
    pub scroll_x: i32,
    pub min_w: i32,
    pub max_w: i32,
    pub pin_w: i32,
    pub gap: i32,
    pub new_tab_w: i32,
}

impl Default for TabStrip {
    fn default() -> Self {
        Self::new()
    }
}

impl TabStrip {
    pub fn new() -> Self {
        Self {
            tabs: Vec::new(),
            active_idx: 0,
            next_id: 1,
            locked_normal_w: None,
            last_normal_w: 168,
            mid_down_id: None,
            scroll_x: 0,
            min_w: 92,
            max_w: 216,
            pin_w: 58,
            gap: 3,
            new_tab_w: 30,
        }
    }

    pub fn tabs(&self) -> &[Tab] {
        &self.tabs
    }

    pub fn active_idx(&self) -> usize {
        self.active_idx
    }

    pub fn active_tab(&self) -> Option<&Tab> {
        self.tabs.get(self.active_idx)
    }

    pub fn locked_normal_width(&self) -> Option<i32> {
        self.locked_normal_w
    }

    pub fn count_pinned(&self) -> usize {
        self.tabs.iter().filter(|t| t.pinned).count()
    }

    pub fn add_tab(&mut self, title: &str, url: &str, pinned: bool, adjacent: bool, switch: bool) -> u64 {
        let id = self.next_id;
        self.next_id += 1;
        self.locked_normal_w = None;

        let n_pinned = self.count_pinned();
        let pos = if pinned {
            n_pinned
        } else if adjacent && !self.tabs.is_empty() {
            (self.active_idx + 1).max(n_pinned).min(self.tabs.len())
        } else {
            self.tabs.len()
        };

        self.tabs.insert(
            pos,
            Tab {
                id,
                title: title.to_owned(),
                url: url.to_owned(),
                pinned,
                muted: false,
                playing_audio: false,
            },
        );
        if switch {
            self.active_idx = pos;
        } else if pos <= self.active_idx && self.tabs.len() > 1 {
            self.active_idx += 1;
        }
        id
    }

    pub fn select(&mut self, idx: usize) {
        if idx < self.tabs.len() {
            self.active_idx = idx;
        }
    }

    pub fn set_title(&mut self, idx: usize, title: &str) {
        if let Some(tab) = self.tabs.get_mut(idx) {
            tab.title = title.to_owned();
        }
    }

    pub fn set_url(&mut self, idx: usize, url: &str) {
        if let Some(tab) = self.tabs.get_mut(idx) {
            tab.url = url.to_owned();
        }
    }

    pub fn close_tab(&mut self, idx: usize, from_mouse: bool) -> Option<Tab> {
        if self.tabs.len() <= 1 || idx >= self.tabs.len() {
            return None;
        }
        if from_mouse && !self.tabs[idx].pinned && self.locked_normal_w.is_none() {
            self.locked_normal_w = Some(self.last_normal_w);
        }
        let closed = self.tabs.remove(idx);
        let rem = self.tabs.len();
        if idx < self.active_idx {
            self.active_idx = self.active_idx.saturating_sub(1).min(rem - 1);
        } else if idx == self.active_idx {
            self.active_idx = idx.min(rem - 1);
        }
        Some(closed)
    }

    pub fn unlock_width(&mut self) {
        self.locked_normal_w = None;
    }

    pub fn middle_down(&mut self, idx: Option<usize>) {
        self.mid_down_id = idx.and_then(|i| self.tabs.get(i)).map(|t| t.id);
    }

    /// Returns `Some(closed_tab)` only when pressed & released inside the same tab (normal OR pinned).
    pub fn middle_up(&mut self, idx: Option<usize>) -> Option<Tab> {
        let down_id = self.mid_down_id.take()?;
        let up_idx = idx?;
        let up_id = self.tabs.get(up_idx)?.id;
        if down_id == up_id && self.tabs.len() > 1 {
            return self.close_tab(up_idx, true);
        }
        None
    }

    pub fn reorder(&mut self, src: usize, dst: usize) -> bool {
        let n = self.tabs.len();
        if src >= n || n <= 1 {
            return false;
        }
        let n_pinned = self.count_pinned();
        let clamped_dst = if self.tabs[src].pinned {
            dst.min(n_pinned.saturating_sub(1))
        } else {
            dst.max(n_pinned.min(n - 1)).min(n - 1)
        };
        if src == clamped_dst {
            return false;
        }
        let active_id = self.tabs.get(self.active_idx).map(|t| t.id);
        let moved = self.tabs.remove(src);
        self.tabs.insert(clamped_dst, moved);
        if let Some(aid) = active_id {
            if let Some(pos) = self.tabs.iter().position(|t| t.id == aid) {
                self.active_idx = pos;
            }
        }
        true
    }

    pub fn compute_widths(&mut self, available_width: i32) -> (Vec<i32>, bool) {
        if self.tabs.is_empty() {
            return (Vec::new(), false);
        }
        let avail = (available_width - self.new_tab_w - 16).max(0);
        let gaps = (self.tabs.len().saturating_sub(1) as i32) * self.gap;
        let n_pinned = self.count_pinned() as i32;
        let n_normal = (self.tabs.len() as i32) - n_pinned;
        let norm_w = if n_normal > 0 {
            if let Some(locked) = self.locked_normal_w {
                locked.clamp(self.min_w, self.max_w)
            } else {
                let rem = avail - n_pinned * self.pin_w - gaps;
                (rem / n_normal).clamp(self.min_w, self.max_w)
            }
        } else {
            0
        };
        if norm_w > 0 {
            self.last_normal_w = norm_w;
        }
        let widths: Vec<i32> = self
            .tabs
            .iter()
            .map(|t| if t.pinned { self.pin_w } else { norm_w })
            .collect();
        let total: i32 = widths.iter().sum::<i32>() + gaps;
        let overflow = total > avail;
        let max_scroll = (total - avail).max(0);
        self.scroll_x = self.scroll_x.clamp(0, max_scroll);
        (widths, overflow)
    }

    pub fn hit_test(&mut self, x: i32, y: i32, bar_width: i32, bar_height: i32) -> TabHit {
        if y < 0 || y >= bar_height {
            return TabHit::None;
        }
        let (widths, _overflow) = self.compute_widths(bar_width);
        let mut cursor = 8 - self.scroll_x;
        let can_close = self.tabs.len() > 1;
        for (idx, (tab, w)) in self.tabs.iter().zip(widths.iter()).enumerate() {
            if x >= cursor && x < cursor + *w {
                if can_close && !tab.pinned && x >= cursor + *w - 22 {
                    return TabHit::Close(idx);
                }
                return TabHit::Select(idx);
            }
            cursor += *w + self.gap;
        }
        let plus_x = cursor.min(bar_width - self.new_tab_w - 6).max(8);
        if x >= plus_x && x < plus_x + self.new_tab_w {
            return TabHit::NewTab;
        }
        TabHit::None
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn left_close_preserves_active_tab_and_locks_width() {
        let mut strip = TabStrip::new();
        strip.add_tab("Pinned", "https://a.example", true, false, false);
        strip.add_tab("Left", "https://b.example", false, false, false);
        let active_id = strip.add_tab("Active", "https://c.example", false, false, true);
        strip.add_tab("Right", "https://d.example", false, false, false);

        let (w_before, _) = strip.compute_widths(640);
        let closed = strip.close_tab(1, true).unwrap();
        assert_eq!(closed.title, "Left");
        assert_eq!(strip.active_tab().unwrap().id, active_id);
        assert!(strip.locked_normal_width().is_some());

        let (w_after, _) = strip.compute_widths(640);
        assert_eq!(w_after[1], w_before[1]);
        strip.unlock_width();
        assert!(strip.locked_normal_width().is_none());
    }

    #[test]
    fn middle_click_closes_pinned_and_normal_safely() {
        let mut strip = TabStrip::new();
        strip.add_tab("Pinned", "https://a.example", true, false, true);
        strip.add_tab("Second", "https://b.example", false, false, false);

        strip.middle_down(Some(0));
        assert!(strip.middle_up(Some(1)).is_none());

        strip.middle_down(Some(0));
        let closed = strip.middle_up(Some(0)).unwrap();
        assert_eq!(closed.title, "Pinned");
        assert_eq!(strip.tabs().len(), 1);
    }

    #[test]
    fn reorder_enforces_pinned_boundary() {
        let mut strip = TabStrip::new();
        strip.add_tab("P1", "https://p1", true, false, false);
        strip.add_tab("N1", "https://n1", false, false, true);
        strip.add_tab("N2", "https://n2", false, false, false);

        assert!(!strip.reorder(1, 0));
        assert!(strip.reorder(1, 2));
        assert_eq!(strip.tabs()[2].title, "N1");
        assert_eq!(strip.active_idx(), 2);
    }
}

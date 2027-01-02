//! Chrome-grade TabStrip state & hit-testing in pure Rust.

use crate::kernels;

#[derive(Debug, Clone, PartialEq)]
pub struct Tab {
    pub id: u64,
    pub title: String,
    pub url: String,
    pub pinned: bool,
    pub muted: bool,
    pub is_playing_audio: bool,
    pub loading: bool,
    pub in_private: bool,
    pub group_id: Option<u8>,
    pub sleeping: bool,
    pub last_active_tick: f32,
    pub force_dark: bool,
    pub crash_timestamps: Vec<u64>,
    pub can_go_back: bool,
    pub can_go_forward: bool,
    pub favicon_uri: String,
}

const FAVICON_URI_MAX_LEN: usize = 2048;

const FAVICON_PALETTE: [u32; 8] = [
    0x7DC9F2, // Brass (BGR: #F2C97D)
    0xF8BD38, // Cyan (#38BDF8)
    0x99D334, // Emerald (#34D399)
    0x5E3FF4, // Rose (#F43F5E)
    0xFA8BA7, // Violet (#A78BFA)
    0x24BFFB, // Amber (#FBBF24)
    0xA6B814, // Teal (#14B8A6)
    0xF16663, // Indigo (#6366F1)
];

/// Validates a WebView2 `FaviconUri` string before storing it on tab state.
/// Allows only `https://`, `http://`, and `data:image/` URIs without control characters.
pub fn sanitize_favicon_uri(raw: &str) -> Option<String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() || trimmed.len() > FAVICON_URI_MAX_LEN {
        return None;
    }
    if trimmed.chars().any(|c| c.is_control()) {
        return None;
    }
    let low = trimmed.to_ascii_lowercase();
    if low.starts_with("https://")
        || low.starts_with("http://")
        || low.starts_with("data:image/png;")
        || low.starts_with("data:image/jpeg;")
        || low.starts_with("data:image/jpg;")
        || low.starts_with("data:image/webp;")
        || low.starts_with("data:image/x-icon;")
        || low.starts_with("data:image/vnd.microsoft.icon;")
        || low.starts_with("data:image/gif;")
    {
        Some(trimmed.to_owned())
    } else {
        None
    }
}

/// Returns a crisp uppercase monogram character for a tab's 14x14 favicon pill fallback.
pub fn favicon_monogram(title: &str, url: &str) -> char {
    if let Some(host) = crate::store::extract_host(url) {
        let bare = host.strip_prefix("www.").unwrap_or(&host);
        if let Some(ch) = bare.chars().find(|c| c.is_ascii_alphanumeric()) {
            return ch.to_ascii_uppercase();
        }
    }
    if let Some(ch) = title.chars().find(|c| c.is_ascii_alphanumeric()) {
        return ch.to_ascii_uppercase();
    }
    'X'
}

/// Deterministic Win32 COLORREF (0x00BBGGRR) for a tab's rounded favicon pill.
pub fn favicon_pill_color(url: &str, title: &str, favicon_uri: &str) -> u32 {
    let seed = crate::store::extract_host(url)
        .filter(|h| !h.is_empty())
        .unwrap_or_else(|| {
            if !favicon_uri.is_empty() {
                favicon_uri.to_owned()
            } else {
                title.to_owned()
            }
        });
    let mut hash: u32 = 0x811C_9DC5;
    for b in seed.bytes() {
        hash ^= u32::from(b.to_ascii_lowercase());
        hash = hash.wrapping_mul(0x0100_0193);
    }
    FAVICON_PALETTE[(hash as usize) % FAVICON_PALETTE.len()]
}

/// Returns `true` when an auto-reload after a renderer crash is allowed
/// (anti-loop cap: max 3 reloads within a 30-second window).
pub fn should_auto_reload_crash(tab: &mut Tab, now_secs: u64) -> bool {
    tab.crash_timestamps
        .retain(|&ts| now_secs.saturating_sub(ts) <= 30);
    if tab.crash_timestamps.len() >= 3 {
        return false;
    }
    tab.crash_timestamps.push(now_secs);
    true
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TabHit {
    None,
    Select(usize),
    Close(usize),
    NewTab,
}

pub const MAX_CLOSED_TABS: usize = 25;

#[derive(Debug, Clone)]
pub struct ClosedTab {
    pub title: String,
    pub url: String,
    pub pinned: bool,
    pub closed_ts: u64,
}

#[derive(Debug, Clone)]
pub struct TabStrip {
    tabs: Vec<Tab>,
    closed_tabs: Vec<ClosedTab>,
    mru_order: Vec<u64>,
    mru_cycle: Option<(Vec<u64>, usize)>,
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
    pub close_w: i32,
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
            closed_tabs: Vec::new(),
            mru_order: Vec::new(),
            mru_cycle: None,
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
            close_w: 22,
        }
    }

    pub fn apply_dpi_metrics(
        &mut self,
        min_w: i32,
        max_w: i32,
        pin_w: i32,
        gap: i32,
        new_tab_w: i32,
        close_w: i32,
    ) {
        self.min_w = min_w.max(40);
        self.max_w = max_w.max(self.min_w);
        self.pin_w = pin_w.max(28);
        self.gap = gap.max(1);
        self.new_tab_w = new_tab_w.max(20);
        self.close_w = close_w.max(16);
        self.locked_normal_w = None;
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
        self.add_tab_ex(title, url, pinned, adjacent, switch, false)
    }

    pub fn add_tab_ex(
        &mut self,
        title: &str,
        url: &str,
        pinned: bool,
        adjacent: bool,
        switch: bool,
        in_private: bool,
    ) -> u64 {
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
                is_playing_audio: false,
                loading: false,
                in_private,
                group_id: None,
                sleeping: false,
                last_active_tick: 0.0,
                force_dark: false,
                crash_timestamps: Vec::new(),
                can_go_back: false,
                can_go_forward: false,
                favicon_uri: String::new(),
            },
        );
        if switch {
            self.active_idx = pos;
            self.mru_promote(id);
        } else {
            if pos <= self.active_idx && self.tabs.len() > 1 {
                self.active_idx += 1;
            }
            self.mru_order.push(id);
        }
        self.mru_cycle = None;
        id
    }

    #[cfg(test)]
    pub fn mru_order(&self) -> &[u64] {
        &self.mru_order
    }

    fn mru_promote(&mut self, id: u64) {
        self.mru_order.retain(|&x| x != id);
        self.mru_order.insert(0, id);
    }

    fn mru_prune(&mut self) {
        let tabs = &self.tabs;
        self.mru_order.retain(|id| tabs.iter().any(|t| t.id == *id));
        for t in tabs {
            if !self.mru_order.contains(&t.id) {
                self.mru_order.push(t.id);
            }
        }
        self.mru_cycle = None;
    }

    /// Steps through MRU tab history (`Ctrl+Tab` / `Ctrl+Shift+Tab`).
    /// Keeps the snapshot stable until `commit_mru_cycle()` is called (e.g. on `Ctrl` release).
    pub fn begin_or_step_mru_cycle(&mut self, reverse: bool) -> Option<usize> {
        if self.tabs.len() < 2 {
            return None;
        }
        let (order, cursor) = if let Some((snap, cur)) = self.mru_cycle.take() {
            (snap, cur)
        } else {
            self.mru_prune();
            (self.mru_order.clone(), 0)
        };
        if order.len() < 2 {
            return None;
        }
        let next_cur = if reverse {
            (cursor + order.len() - 1) % order.len()
        } else {
            (cursor + 1) % order.len()
        };
        let target_id = order[next_cur];
        let target_idx = self.tabs.iter().position(|t| t.id == target_id)?;
        self.active_idx = target_idx;
        self.mru_cycle = Some((order, next_cur));
        Some(target_idx)
    }

    pub fn commit_mru_cycle(&mut self) {
        if self.mru_cycle.take().is_some() {
            if let Some(id) = self.tabs.get(self.active_idx).map(|t| t.id) {
                self.mru_promote(id);
            }
        }
    }

    pub fn select(&mut self, idx: usize) {
        if idx < self.tabs.len() {
            self.active_idx = idx;
            self.mru_cycle = None;
            let id = self.tabs[idx].id;
            self.mru_promote(id);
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

    pub fn set_loading(&mut self, idx: usize, loading: bool) {
        if let Some(tab) = self.tabs.get_mut(idx) {
            tab.loading = loading;
        }
    }

    pub fn set_group(&mut self, idx: usize, group_id: Option<u8>) {
        if let Some(tab) = self.tabs.get_mut(idx) {
            tab.group_id = group_id.filter(|&g| (1..=5).contains(&g));
        }
    }

    pub fn set_nav_state(&mut self, idx: usize, can_back: bool, can_fwd: bool) {
        if let Some(tab) = self.tabs.get_mut(idx) {
            tab.can_go_back = can_back;
            tab.can_go_forward = can_fwd;
        }
    }

    pub fn set_favicon_uri(&mut self, idx: usize, uri: &str) {
        if let Some(tab) = self.tabs.get_mut(idx) {
            tab.favicon_uri = sanitize_favicon_uri(uri).unwrap_or_default();
        }
    }

    pub fn set_playing_audio(&mut self, idx: usize, playing: bool) {
        if let Some(tab) = self.tabs.get_mut(idx) {
            tab.is_playing_audio = playing;
        }
    }

    pub fn set_force_dark(&mut self, idx: usize, enabled: bool) {
        if let Some(tab) = self.tabs.get_mut(idx) {
            tab.force_dark = enabled;
        }
    }

    pub fn touch_active(&mut self, now_tick: f32) {
        if let Some(tab) = self.tabs.get_mut(self.active_idx) {
            tab.last_active_tick = now_tick;
            tab.sleeping = false;
        }
    }

    pub fn wake_tab(&mut self, idx: usize, now_tick: f32) {
        if let Some(tab) = self.tabs.get_mut(idx) {
            tab.sleeping = false;
            tab.last_active_tick = now_tick;
        }
    }

    pub fn set_sleeping(&mut self, idx: usize, sleeping: bool) {
        if let Some(tab) = self.tabs.get_mut(idx) {
            tab.sleeping = sleeping;
        }
    }

    pub fn check_crash_reload(&mut self, idx: usize, now_secs: u64) -> bool {
        let Some(tab) = self.tabs.get_mut(idx) else {
            return false;
        };
        should_auto_reload_crash(tab, now_secs)
    }

    /// Uses the statically linked C99 `xl_xvm_pick_victim` kernel to choose the best
    /// idle candidate tab (non-active, non-pinned, non-audio, non-sleeping, non-whitelisted)
    /// to put to sleep.
    pub fn pick_tab_to_sleep_with<F>(
        &self,
        now_tick: f32,
        idle_secs: f32,
        mut is_whitelisted: F,
    ) -> Option<usize>
    where
        F: FnMut(&str) -> bool,
    {
        let mut candidate_indices = Vec::new();
        let mut last_ticks = Vec::new();
        let mut hits = Vec::new();
        let mut raw_kbs = Vec::new();

        for (idx, tab) in self.tabs.iter().enumerate() {
            if idx == self.active_idx
                || tab.pinned
                || tab.is_playing_audio
                || tab.sleeping
                || is_whitelisted(&tab.url)
            {
                continue;
            }
            if now_tick - tab.last_active_tick < idle_secs {
                continue;
            }
            candidate_indices.push(idx);
            last_ticks.push(tab.last_active_tick);
            hits.push(if tab.group_id.is_some() { 2.0_f32 } else { 0.0_f32 });
            raw_kbs.push(if tab.in_private { 64.0_f32 } else { 128.0_f32 });
        }

        let rel = kernels::xvm_pick_victim(&last_ticks, &hits, &raw_kbs, now_tick)?;
        candidate_indices.get(rel).copied()
    }

    #[cfg(test)]
    pub fn sleep_idle_tabs(&mut self, now_tick: f32, idle_secs: f32, max_to_sleep: usize) -> Vec<u64> {
        self.sleep_idle_tabs_with(now_tick, idle_secs, max_to_sleep, |_| false)
    }

    pub fn sleep_idle_tabs_with<F>(
        &mut self,
        now_tick: f32,
        idle_secs: f32,
        max_to_sleep: usize,
        mut is_whitelisted: F,
    ) -> Vec<u64>
    where
        F: FnMut(&str) -> bool,
    {
        let mut slept = Vec::new();
        for _ in 0..max_to_sleep {
            let Some(victim_idx) = self.pick_tab_to_sleep_with(now_tick, idle_secs, &mut is_whitelisted) else {
                break;
            };
            self.set_sleeping(victim_idx, true);
            slept.push(self.tabs[victim_idx].id);
        }
        slept
    }

    #[cfg(test)]
    pub fn duplicate_count(&self) -> usize {
        let mut seen: Vec<&str> = Vec::new();
        let mut dups = 0_usize;
        for tab in &self.tabs {
            let u = tab.url.trim();
            if seen.contains(&u) {
                dups += 1;
            } else {
                seen.push(u);
            }
        }
        dups
    }

    /// Removes duplicate non-pinned tabs sharing the exact same URL, keeping the active/first copy.
    pub fn deduplicate_tabs(&mut self) -> Vec<Tab> {
        let active_id = self.tabs.get(self.active_idx).map(|t| t.id);
        let mut kept_urls: Vec<String> = Vec::new();
        // Reserve active tab's URL first so we never drop the active tab in favor of a duplicate.
        if let Some(tab) = self.tabs.get(self.active_idx) {
            kept_urls.push(tab.url.trim().to_owned());
        }
        // Reserve pinned tabs' URLs too.
        for tab in &self.tabs {
            if tab.pinned {
                let u = tab.url.trim().to_owned();
                if !kept_urls.contains(&u) {
                    kept_urls.push(u);
                }
            }
        }
        let mut removed = Vec::new();
        let mut seen_kept: Vec<String> = Vec::new();
        let mut i = 0;
        while i < self.tabs.len() {
            let is_active = active_id == Some(self.tabs[i].id);
            let is_pinned = self.tabs[i].pinned;
            let u = self.tabs[i].url.trim().to_owned();
            if is_active || is_pinned {
                if !seen_kept.contains(&u) {
                    seen_kept.push(u);
                }
                i += 1;
            } else if kept_urls.contains(&u) || seen_kept.contains(&u) {
                if self.tabs.len() > 1 {
                    let c = self.tabs.remove(i);
                    self.push_closed(&c);
                    removed.push(c);
                } else {
                    i += 1;
                }
            } else {
                seen_kept.push(u);
                i += 1;
            }
        }
        if let Some(aid) = active_id {
            if let Some(pos) = self.tabs.iter().position(|t| t.id == aid) {
                self.active_idx = pos;
            }
        }
        self.mru_prune();
        removed
    }

    pub fn toggle_mute(&mut self, idx: usize) -> Option<bool> {
        let tab = self.tabs.get_mut(idx)?;
        tab.muted = !tab.muted;
        Some(tab.muted)
    }

    pub fn toggle_pin(&mut self, idx: usize) -> Option<bool> {
        let tab = self.tabs.get(idx)?;
        let new_pin = !tab.pinned;
        let active_id = self.tabs.get(self.active_idx).map(|t| t.id);
        let mut moved = self.tabs.remove(idx);
        moved.pinned = new_pin;
        let n_pinned = self.count_pinned();
        self.tabs.insert(n_pinned, moved);
        if let Some(aid) = active_id {
            if let Some(pos) = self.tabs.iter().position(|t| t.id == aid) {
                self.active_idx = pos;
            }
        }
        Some(new_pin)
    }

    pub fn duplicate_tab(&mut self, idx: usize) -> Option<u64> {
        let src = self.tabs.get(idx)?;
        let title = src.title.clone();
        let url = src.url.clone();
        let pinned = src.pinned;
        self.active_idx = idx;
        Some(self.add_tab(&title, &url, pinned, !pinned, true))
    }

    pub fn closed_tabs(&self) -> &[ClosedTab] {
        &self.closed_tabs
    }

    pub fn clear_closed_tabs(&mut self) {
        self.closed_tabs.clear();
    }

    pub fn reopen_closed(&mut self) -> Option<u64> {
        let rec = self.closed_tabs.pop()?;
        Some(self.add_tab(&rec.title, &rec.url, rec.pinned, false, true))
    }

    /// Reopens a closed tab by index from newest (`0` = most recently closed).
    pub fn reopen_closed_at(&mut self, idx_from_newest: usize) -> Option<u64> {
        if idx_from_newest >= self.closed_tabs.len() {
            return None;
        }
        let pos = self.closed_tabs.len() - 1 - idx_from_newest;
        let rec = self.closed_tabs.remove(pos);
        Some(self.add_tab(&rec.title, &rec.url, rec.pinned, false, true))
    }

    pub fn close_right(&mut self, idx: usize) -> Vec<Tab> {
        if idx >= self.tabs.len() {
            return Vec::new();
        }
        let active_id = self.tabs.get(self.active_idx).map(|t| t.id);
        let mut removed = Vec::new();
        let mut i = self.tabs.len();
        while i > idx + 1 && self.tabs.len() > 1 {
            i -= 1;
            if !self.tabs[i].pinned {
                let c = self.tabs.remove(i);
                self.push_closed(&c);
                removed.push(c);
            }
        }
        if let Some(aid) = active_id {
            if let Some(pos) = self.tabs.iter().position(|t| t.id == aid) {
                self.active_idx = pos;
            } else {
                self.active_idx = self.active_idx.min(self.tabs.len().saturating_sub(1));
            }
        }
        self.mru_prune();
        removed
    }

    pub fn close_others(&mut self, keep_idx: usize) -> Vec<Tab> {
        let Some(keep_id) = self.tabs.get(keep_idx).map(|t| t.id) else {
            return Vec::new();
        };
        let mut removed = Vec::new();
        let mut i = self.tabs.len();
        while i > 0 && self.tabs.len() > 1 {
            i -= 1;
            if self.tabs[i].id != keep_id && !self.tabs[i].pinned {
                let c = self.tabs.remove(i);
                self.push_closed(&c);
                removed.push(c);
            }
        }
        if let Some(pos) = self.tabs.iter().position(|t| t.id == keep_id) {
            self.active_idx = pos;
        }
        self.mru_prune();
        removed
    }

    fn push_closed(&mut self, tab: &Tab) {
        if tab.in_private {
            return;
        }
        if tab.url.starts_with("http://") || tab.url.starts_with("https://") {
            self.closed_tabs.push(ClosedTab {
                title: tab.title.clone(),
                url: tab.url.clone(),
                pinned: tab.pinned,
                closed_ts: crate::store::now_unix_secs(),
            });
            while self.closed_tabs.len() > MAX_CLOSED_TABS {
                self.closed_tabs.remove(0);
            }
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
        self.push_closed(&closed);
        let rem = self.tabs.len();
        let closed_active = idx == self.active_idx;
        if idx < self.active_idx {
            self.active_idx = self.active_idx.saturating_sub(1).min(rem - 1);
        } else if closed_active {
            self.active_idx = idx.min(rem - 1);
        }
        self.mru_prune();
        if closed_active {
            if let Some(id) = self.tabs.get(self.active_idx).map(|t| t.id) {
                self.mru_promote(id);
            }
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

    /// Scrolls the tab strip horizontally by `delta`, clamped to `[0, max_scroll]`.
    /// Returns `true` when `scroll_x` actually changed.
    pub fn scroll_by(&mut self, delta: i32, available_width: i32) -> bool {
        let prev = self.scroll_x;
        let (widths, _overflow) = self.compute_widths(available_width);
        if widths.is_empty() {
            return false;
        }
        let avail = (available_width - self.new_tab_w - 16).max(0);
        let gaps = (widths.len().saturating_sub(1) as i32) * self.gap;
        let total: i32 = widths.iter().sum::<i32>() + gaps;
        let max_scroll = (total - avail).max(0);
        self.scroll_x = (prev + delta).clamp(0, max_scroll);
        self.scroll_x != prev
    }

    /// Returns strip-local `(left, right)` pixel span for tab `idx`, clipped to `[0, available_width]`.
    /// Returns `None` if `idx` is out of range or scrolled completely outside the visible strip.
    pub fn tab_span(&mut self, idx: usize, available_width: i32) -> Option<(i32, i32)> {
        if idx >= self.tabs.len() || available_width <= 0 {
            return None;
        }
        let (widths, _overflow) = self.compute_widths(available_width);
        let mut cursor = 8 - self.scroll_x;
        for (i, w) in widths.iter().enumerate() {
            let right = cursor + *w;
            if i == idx {
                if right <= 0 || cursor >= available_width {
                    return None;
                }
                return Some((cursor.max(0), right.min(available_width)));
            }
            cursor = right + self.gap;
        }
        None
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
                if can_close && !tab.pinned && x >= cursor + *w - self.close_w {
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

    #[test]
    fn reopen_pin_mute_duplicate_and_batch_close() {
        let mut strip = TabStrip::new();
        strip.add_tab("P1", "https://p1.example", true, false, false);
        strip.add_tab("A", "https://a.example", false, false, true);
        strip.add_tab("B", "https://b.example", false, false, false);
        strip.add_tab("C", "https://c.example", false, false, false);

        assert_eq!(strip.toggle_mute(1), Some(true));
        assert!(strip.tabs()[1].muted);

        let closed = strip.close_tab(2, false).unwrap();
        assert_eq!(closed.title, "B");
        let reopened_id = strip.reopen_closed().unwrap();
        assert_eq!(strip.active_tab().unwrap().id, reopened_id);
        assert_eq!(strip.active_tab().unwrap().url, "https://b.example");

        let dup_id = strip.duplicate_tab(1).unwrap();
        assert_eq!(strip.active_tab().unwrap().id, dup_id);

        assert_eq!(strip.toggle_pin(strip.active_idx()), Some(true));
        assert_eq!(strip.count_pinned(), 2);

        let removed = strip.close_right(1);
        assert!(!removed.is_empty());
        assert_eq!(strip.count_pinned(), 2);
    }

    #[test]
    fn in_private_tabs_are_excluded_from_closed_stack() {
        let mut strip = TabStrip::new();
        strip.add_tab("Keep", "https://keep.example", false, false, true);
        strip.add_tab_ex("Secret", "https://secret.example", false, false, false, true);
        let closed = strip.close_tab(1, false).unwrap();
        assert!(closed.in_private);
        assert!(strip.reopen_closed().is_none());
    }

    #[test]
    fn tab_groups_accept_valid_range_and_clear() {
        let mut strip = TabStrip::new();
        strip.add_tab("G", "https://g.example", false, false, true);
        strip.set_group(0, Some(3));
        assert_eq!(strip.tabs()[0].group_id, Some(3));
        strip.set_group(0, Some(9));
        assert_eq!(strip.tabs()[0].group_id, None);
        strip.set_group(0, Some(1));
        strip.set_group(0, None);
        assert_eq!(strip.tabs()[0].group_id, None);
    }

    #[test]
    fn should_auto_reload_crash_caps_at_three_per_30s() {
        let mut strip = TabStrip::new();
        strip.add_tab("C", "https://c.example", false, false, true);
        let tab = &mut strip.tabs[0];
        assert!(should_auto_reload_crash(tab, 100));
        assert!(should_auto_reload_crash(tab, 110));
        assert!(should_auto_reload_crash(tab, 120));
        assert!(!should_auto_reload_crash(tab, 125));
        assert!(should_auto_reload_crash(tab, 131));
    }

    #[test]
    fn sleep_idle_tabs_uses_xvm_pick_victim_and_skips_protected_tabs() {
        let mut strip = TabStrip::new();
        strip.add_tab("Pinned", "https://pin.example", true, false, false);
        let audio_id = strip.add_tab("Audio", "https://aud.example", false, false, false);
        let old_id = strip.add_tab("OldIdle", "https://old.example", false, false, false);
        strip.add_tab("RecentIdle", "https://rec.example", false, false, false);
        strip.add_tab("Active", "https://act.example", false, false, true);

        strip.tabs[0].last_active_tick = 0.0;
        strip.tabs[1].last_active_tick = 0.0;
        strip.set_playing_audio(1, true);
        strip.tabs[2].last_active_tick = 10.0;
        strip.tabs[3].last_active_tick = 800.0;
        strip.tabs[4].last_active_tick = 0.0;

        let slept = strip.sleep_idle_tabs(1200.0, 300.0, 1);
        assert_eq!(slept, vec![old_id]);
        assert!(strip.tabs[2].sleeping);
        assert!(!strip.tabs[0].sleeping);
        assert!(!strip.tabs[1].sleeping);
        assert_ne!(slept[0], audio_id);
        assert!(!strip.tabs[4].sleeping);
    }

    #[test]
    fn closed_tabs_picker_caps_at_25_and_restores_by_index() {
        let mut strip = TabStrip::new();
        strip.add_tab("Keep", "https://keep.example", false, false, true);
        for i in 0..30 {
            strip.add_tab(&format!("T{i}"), &format!("https://t{i}.example"), false, false, false);
            strip.close_tab(1, false);
        }
        assert_eq!(strip.closed_tabs().len(), MAX_CLOSED_TABS);
        assert_eq!(strip.closed_tabs().last().unwrap().title, "T29");
        // index 1 from newest = T28
        let restored = strip.reopen_closed_at(1).unwrap();
        assert_eq!(strip.active_tab().unwrap().id, restored);
        assert_eq!(strip.active_tab().unwrap().title, "T28");
        assert_eq!(strip.closed_tabs().len(), MAX_CLOSED_TABS - 1);
        strip.clear_closed_tabs();
        assert!(strip.closed_tabs().is_empty());
    }

    #[test]
    fn sleep_idle_tabs_with_skips_never_sleep_whitelist() {
        let mut strip = TabStrip::new();
        strip.add_tab("Local", "http://localhost:3000/app", false, false, false);
        strip.add_tab("Meet", "https://meet.google.com/xyz", false, false, false);
        let normal_id = strip.add_tab("Blog", "https://blog.example/post", false, false, false);
        strip.add_tab("Active", "https://act.example/", false, false, true);

        let slept = strip.sleep_idle_tabs_with(1200.0, 300.0, 3, |u| {
            u.contains("localhost") || u.contains("meet.google.com")
        });
        assert_eq!(slept, vec![normal_id]);
        assert!(!strip.tabs[0].sleeping);
        assert!(!strip.tabs[1].sleeping);
        assert!(strip.tabs[2].sleeping);
    }

    #[test]
    fn deduplicate_tabs_preserves_active_and_pinned() {
        let mut strip = TabStrip::new();
        let pin_id = strip.add_tab("Pin", "https://a.example/", true, false, false);
        strip.add_tab("DupPin", "https://a.example/", false, false, false);
        strip.add_tab("Dup1", "https://b.example/", false, false, false);
        let act_id = strip.add_tab("ActiveB", "https://b.example/", false, false, true);
        strip.add_tab("Unique", "https://c.example/", false, false, false);

        assert_eq!(strip.duplicate_count(), 2);
        let removed = strip.deduplicate_tabs();
        assert_eq!(removed.len(), 2);
        assert_eq!(strip.tabs().len(), 3);
        assert_eq!(strip.tabs()[0].id, pin_id);
        assert_eq!(strip.active_tab().unwrap().id, act_id);
        assert_eq!(strip.duplicate_count(), 0);
    }

    #[test]
    fn sanitize_favicon_uri_allows_http_https_and_safe_image_data() {
        assert_eq!(
            sanitize_favicon_uri("https://github.com/favicon.ico"),
            Some("https://github.com/favicon.ico".to_owned())
        );
        assert_eq!(
            sanitize_favicon_uri("http://localhost:8080/icon.png"),
            Some("http://localhost:8080/icon.png".to_owned())
        );
        assert!(sanitize_favicon_uri("data:image/png;base64,iVBOR").is_some());
        assert!(sanitize_favicon_uri("javascript:alert(1)").is_none());
        assert!(sanitize_favicon_uri("file:///C:/Windows/win.ini").is_none());
        assert!(sanitize_favicon_uri("https://example.com/a\n.ico").is_none());
        assert!(sanitize_favicon_uri("data:text/html,<script>").is_none());
        assert!(sanitize_favicon_uri(&"a".repeat(FAVICON_URI_MAX_LEN + 1)).is_none());
        assert!(sanitize_favicon_uri("").is_none());
    }

    #[test]
    fn favicon_monogram_strips_www_and_falls_back_cleanly() {
        assert_eq!(favicon_monogram("Ignored", "https://www.github.com/foo"), 'G');
        assert_eq!(favicon_monogram("Docs", "https://developer.mozilla.org"), 'D');
        assert_eq!(favicon_monogram("New Tab", "xeno://newtab"), 'N');
        assert_eq!(favicon_monogram("***", "about:blank"), 'X');
    }

    #[test]
    fn favicon_pill_color_is_deterministic_per_host() {
        let c1 = favicon_pill_color("https://github.com/a", "A", "");
        let c2 = favicon_pill_color("https://GITHUB.com/b", "B", "");
        assert_eq!(c1, c2);
        assert!(FAVICON_PALETTE.contains(&c1));
    }

    #[test]
    fn set_favicon_uri_stores_valid_and_clears_invalid() {
        let mut strip = TabStrip::new();
        strip.add_tab("GitHub", "https://github.com", false, false, true);
        strip.set_favicon_uri(0, "https://github.com/favicon.ico");
        assert_eq!(strip.tabs()[0].favicon_uri, "https://github.com/favicon.ico");
        strip.set_favicon_uri(0, "javascript:alert(1)");
        assert!(strip.tabs()[0].favicon_uri.is_empty());
    }

    #[test]
    fn tab_span_returns_visible_bounds_and_none_when_offscreen() {
        let mut strip = TabStrip::new();
        for i in 0..8 {
            strip.add_tab(&format!("Tab{i}"), &format!("https://t{i}.example"), false, false, i == 0);
        }
        let (l0, r0) = strip.tab_span(0, 320).unwrap();
        assert_eq!(l0, 8);
        assert!(r0 > l0);
        assert_eq!(strip.tab_span(99, 320), None);
        assert_eq!(strip.tab_span(7, 320), None);
        assert!(strip.scroll_by(500, 320));
        assert_eq!(strip.tab_span(0, 320), None);
        assert!(strip.tab_span(7, 320).is_some());
        assert!(!strip.scroll_by(500, 320));
    }

    #[test]
    fn apply_dpi_metrics_scales_hit_test_close_zone() {
        let mut strip = TabStrip::new();
        strip.add_tab("One", "https://one.example", false, false, true);
        strip.add_tab("Two", "https://two.example", false, false, false);
        strip.apply_dpi_metrics(184, 432, 116, 6, 60, 44);
        assert_eq!(strip.close_w, 44);
        let (l0, r0) = strip.tab_span(0, 960).unwrap();
        assert_eq!(strip.hit_test(r0 - 10, 10, 960, 76), TabHit::Close(0));
        assert_eq!(strip.hit_test(l0 + 10, 10, 960, 76), TabHit::Select(0));
    }

    #[test]
    fn mru_order_tracks_selection_and_prunes_closed_tabs() {
        let mut strip = TabStrip::new();
        let a = strip.add_tab("A", "https://a.example", false, false, true);
        let b = strip.add_tab("B", "https://b.example", false, false, true);
        let c = strip.add_tab("C", "https://c.example", false, false, true);
        assert_eq!(strip.mru_order(), &[c, b, a]);
        strip.select(0);
        assert_eq!(strip.mru_order(), &[a, c, b]);
        strip.close_tab(2, false);
        assert_eq!(strip.mru_order(), &[a, b]);
    }

    #[test]
    fn mru_cycle_steps_forward_and_backward_then_commits() {
        let mut strip = TabStrip::new();
        let a = strip.add_tab("A", "https://a.example", false, false, true);
        let b = strip.add_tab("B", "https://b.example", false, false, true);
        let c = strip.add_tab("C", "https://c.example", false, false, true);
        assert_eq!(strip.begin_or_step_mru_cycle(false), Some(1));
        assert_eq!(strip.active_tab().unwrap().id, b);
        assert_eq!(strip.begin_or_step_mru_cycle(false), Some(0));
        assert_eq!(strip.active_tab().unwrap().id, a);
        assert_eq!(strip.begin_or_step_mru_cycle(true), Some(1));
        assert_eq!(strip.active_tab().unwrap().id, b);
        strip.commit_mru_cycle();
        assert_eq!(strip.mru_order(), &[b, c, a]);
    }

    #[test]
    fn mru_single_tab_returns_none() {
        let mut strip = TabStrip::new();
        strip.add_tab("Only", "https://only.example", false, false, true);
        assert_eq!(strip.begin_or_step_mru_cycle(false), None);
        assert_eq!(strip.begin_or_step_mru_cycle(true), None);
    }

    #[test]
    fn mru_direct_select_cancels_active_cycle() {
        let mut strip = TabStrip::new();
        let a = strip.add_tab("A", "https://a.example", false, false, true);
        let b = strip.add_tab("B", "https://b.example", false, false, true);
        let c = strip.add_tab("C", "https://c.example", false, false, true);
        let _ = strip.begin_or_step_mru_cycle(false); // at b
        strip.select(0); // explicit jump to a
        strip.commit_mru_cycle();
        assert_eq!(strip.mru_order(), &[a, c, b]);
    }
}

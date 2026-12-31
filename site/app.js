(() => {
  const cfg = window.WARDOGS_STATS || {};
  const SITE_NAME = cfg.name || "WARDOGS Stats Weekly";
  const PAGE_SIZE = 50;
  const RANK_INDEX = { level: 7, xp: 8, cash: 9, gold: 10, unlocks: 11 };
  const VALUE_INDEX = { name: 0, level: 2, xp: 3, cash: 4, gold: 5, unlocks: 6 };

  const state = {
    data: null,
    board: "level",
    query: "",
    sortKey: "rank",
    sortDir: "asc",
    page: 1,
    climber: "level",
  };

  const $ = (id) => document.getElementById(id);

  function applyName() {
    document.title = SITE_NAME;
    $("site-name").textContent = SITE_NAME;
    $("hero-title").textContent = SITE_NAME;
    const og = document.querySelector('meta[property="og:title"]');
    if (og) og.setAttribute("content", SITE_NAME);
  }

  function fmt(n) {
    if (n === null || n === undefined || Number.isNaN(n)) return "—";
    return Number(n).toLocaleString("en-US");
  }

  function fmtWhen(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString("en-US", {
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
      timeZoneName: "short",
    });
  }

  function escapeHtml(value) {
    return String(value)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function isLocalHost() {
    return ["localhost", "127.0.0.1"].includes(location.hostname);
  }

  async function fetchJson(url) {
    const res = await fetch(url, { cache: "no-store" });
    if (!res.ok) throw new Error(`${url} -> ${res.status}`);
    return res.json();
  }

  async function loadData() {
    const local = "./data/site.json";
    const remote = cfg.dataUrl;
    const order = isLocalHost() ? [local, remote] : [remote, local];
    let lastError = null;
    for (const url of order) {
      if (!url) continue;
      try {
        const data = await fetchJson(url);
        data._source = url;
        return data;
      } catch (err) {
        lastError = err;
      }
    }
    throw lastError || new Error("No stats data available");
  }

  function renderHeadlines(data) {
    const latest = data.latest || {};
    document.querySelector('[data-stat="steam"]').textContent = fmt(latest.steamPlayers);
    document.querySelector('[data-stat="tracker"]').textContent = fmt(latest.trackerPlayers);
    document.querySelector('[data-stat="board"]').textContent = fmt(latest.leaderboardTotal);
    document.querySelector('[data-stat="updated"]').textContent = fmtWhen(latest.capturedAt);
    $("updated").textContent = latest.capturedAt
      ? `Updated ${fmtWhen(latest.capturedAt)}`
      : "No snapshot yet";
    const bits = [];
    if (latest.trackerOverall) bits.push(`Tracker status: ${latest.trackerOverall}`);
    if (latest.officialServers != null) bits.push(`${fmt(latest.officialServers)} official servers`);
    if (latest.usualPlayers != null) bits.push(`usual for this hour: ${fmt(latest.usualPlayers)}`);
    bits.push("Tracked players are the WARDOGS Tracker leaderboard sample, not every WARDOGS player.");
    $("status-line").textContent = bits.join(" · ");
  }

  function currentClimbers() {
    const climbers = (state.data && state.data.climbers) || {};
    return climbers[state.climber] || [];
  }

  function renderClimbers() {
    const climbers = (state.data && state.data.climbers) || {};
    const list = $("climber-list");
    $("climber-note").textContent = climbers.ready
      ? climbers.note
      : climbers.reason || "Climbers appear once snapshot history is long enough.";
    const rows = currentClimbers();
    if (!climbers.ready || !rows.length) {
      list.innerHTML = `<li class="empty">${escapeHtml(
        climbers.ready ? "No gains recorded in this window yet." : climbers.reason || "History is still building."
      )}</li>`;
      return;
    }
    const unit = state.climber === "xp" ? "XP" : state.climber === "rank" ? "places" : "levels";
    list.innerHTML = rows
      .map((row, i) => {
        const detail =
          state.climber === "rank"
            ? `#${fmt(row.rankBefore)} → #${fmt(row.rankAfter)}`
            : state.climber === "xp"
              ? `${fmt(row.xpBefore)} → ${fmt(row.xpAfter)} XP`
              : `Lv ${fmt(row.levelBefore)} → ${fmt(row.levelAfter)}`;
        return `<li>
          <span class="place">${i + 1}</span>
          <span>
            <strong>${escapeHtml(row.name)}</strong>
            <span class="player-id">${escapeHtml(detail)}</span>
          </span>
          <span class="gain">+${fmt(row.gained)} ${unit}</span>
        </li>`;
      })
      .join("");
  }

  function filteredPlayers() {
    const players = (state.data && state.data.players) || [];
    const q = state.query.trim().toLowerCase();
    const rankIdx = RANK_INDEX[state.board];
    let rows = players.filter((row) => !q || String(row[0]).toLowerCase().includes(q));
    const dir = state.sortDir === "desc" ? -1 : 1;
    rows = rows.slice().sort((a, b) => {
      if (state.sortKey === "rank") {
        return dir * ((a[rankIdx] || 10 ** 9) - (b[rankIdx] || 10 ** 9));
      }
      if (state.sortKey === "name") {
        return dir * String(a[0]).localeCompare(String(b[0]), "en", { sensitivity: "base" });
      }
      const idx = state.sortKey === "value" ? VALUE_INDEX[state.board] : VALUE_INDEX[state.sortKey];
      const av = a[idx] == null ? -1 : a[idx];
      const bv = b[idx] == null ? -1 : b[idx];
      if (av === bv) return (a[rankIdx] || 0) - (b[rankIdx] || 0);
      return dir * (av - bv);
    });
    return rows;
  }

  function renderBoard() {
    const rows = filteredPlayers();
    const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
    if (state.page > pages) state.page = pages;
    const start = (state.page - 1) * PAGE_SIZE;
    const slice = rows.slice(start, start + PAGE_SIZE);
    const rankIdx = RANK_INDEX[state.board];
    $("board-count").textContent = `${fmt(rows.length)} tracked players`;
    const valueBtn = $("mobile-value-sort");
    if (valueBtn) valueBtn.textContent = state.board === "xp" ? "XP" : state.board[0].toUpperCase() + state.board.slice(1);
    $("page-label").textContent = `Page ${state.page} of ${pages}`;
    $("prev-page").disabled = state.page <= 1;
    $("next-page").disabled = state.page >= pages;
    document.querySelectorAll("#leaderboards .sort").forEach((btn) => {
      btn.classList.toggle("is-on", btn.dataset.sort === state.sortKey);
    });
    if (!slice.length) {
      $("board-body").innerHTML = `<tr><td colspan="7">No tracked players match that search.</td></tr>`;
      return;
    }
    $("board-body").innerHTML = slice
      .map((row) => {
        const steam = `https://steamcommunity.com/profiles/${encodeURIComponent(row[1])}`;
        return `<tr>
          <td class="num">${fmt(row[rankIdx])}</td>
          <td>
            <a class="player-name" href="${steam}" rel="noopener noreferrer">${escapeHtml(row[0])}</a>
            <span class="player-id hide-sm-inline">${escapeHtml(row[1])}</span>
          </td>
          <td class="num show-sm">${fmt(row[VALUE_INDEX[state.board]])}</td>
          <td class="num hide-sm">${fmt(row[2])}</td>
          <td class="num hide-sm">${fmt(row[3])}</td>
          <td class="num hide-sm">${fmt(row[4])}</td>
          <td class="num hide-sm">${fmt(row[5])}</td>
          <td class="num hide-sm">${fmt(row[6])}</td>
        </tr>`;
      })
      .join("");
  }

  function renderBars(el, items, valueKey, maxHint) {
    if (!items.length) {
      el.innerHTML = `<p class="empty">Role sample is not in this snapshot.</p>`;
      return;
    }
    const max = maxHint || Math.max(...items.map((item) => Number(item[valueKey]) || 0), 1);
    el.innerHTML = items
      .map((item) => {
        const value = Number(item[valueKey]) || 0;
        const width = Math.max(4, Math.round((value / max) * 100));
        return `<div class="bar-row">
          <span>${escapeHtml(item.role)}</span>
          <div class="bar-track"><div class="bar-fill" style="width:${width}%"></div></div>
          <strong>${fmt(value)}</strong>
        </div>`;
      })
      .join("");
  }

  function renderRoles(data) {
    const roles = data.roles || {};
    renderBars($("role-mains"), roles.mains || [], "players");
    renderBars($("role-avgs"), roles.averages || [], "avgLevel");
  }

  function lineChart(el, series, labels) {
    const w = 640;
    const h = 196;
    const pad = { l: 58, r: 12, t: 16, b: 36 };
    const values = series.flatMap((s) => s.points.filter((n) => n != null));
    if (!values.length) {
      el.innerHTML = `<p class="empty">Not enough history to draw this chart yet.</p>`;
      return;
    }
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = Math.max(max - min, 1);
    const innerW = w - pad.l - pad.r;
    const innerH = h - pad.t - pad.b;
    const x = (i, n) => pad.l + (n <= 1 ? innerW / 2 : (i / (n - 1)) * innerW);
    const y = (v) => pad.t + innerH - ((v - min) / span) * innerH;
    const paths = series
      .map((s) => {
        const n = s.points.length;
        const d = s.points
          .map((v, i) => (v == null ? null : `${i === 0 || s.points[i - 1] == null ? "M" : "L"}${x(i, n).toFixed(1)},${y(v).toFixed(1)}`))
          .filter(Boolean)
          .join(" ");
        return `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="2.4"></path>`;
      })
      .join("");
    const first = labels[0] || "";
    const last = labels[labels.length - 1] || "";
    el.innerHTML = `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="Player count chart">
      <text x="6" y="${pad.t + 4}" fill="#93a1b0" font-size="11">${fmt(max)}</text>
      ${paths}
      <text x="${pad.l}" y="${h - 10}" fill="#93a1b0" font-size="11">${escapeHtml(first)}</text>
      <text x="${w - pad.r}" y="${h - 10}" fill="#93a1b0" font-size="11" text-anchor="end">${escapeHtml(last)}</text>
    </svg>`;
  }

  function renderTrends(data) {
    const history = data.history || [];
    $("trend-note").textContent =
      history.length < 2
        ? "Only one snapshot is stored so far. The daily pull will fill in this trend."
        : `${history.length} snapshots on file. Early history is sparse until more daily pulls land.`;
    lineChart(
      $("history-chart"),
      [
        { color: "#f0b429", points: history.map((h) => h.steamPlayers) },
        { color: "#6cb6ff", points: history.map((h) => h.trackerPlayers) },
      ],
      history.map((h) => (h.capturedAt || "").slice(5, 10))
    );
    $("history-chart").insertAdjacentHTML(
      "beforeend",
      `<div class="legend"><span><i style="background:#f0b429"></i>Steam</span><span><i style="background:#6cb6ff"></i>Tracker</span></div>`
    );
    const hourly = data.hourly || [];
    lineChart(
      $("hourly-chart"),
      [{ color: "#b6f25c", points: hourly.map((h) => h.players) }],
      hourly.length ? [`${hourly[0].hoursAgo}h ago`, "now"] : []
    );
  }

  function setupNewsletter() {
    const url = (cfg.newsletterUrl || "").trim();
    const btn = $("newsletter-btn");
    const input = $("newsletter-email");
    const note = $("newsletter-note");
    if (url) {
      btn.disabled = false;
      btn.textContent = "Open signup";
      input.disabled = true;
      note.textContent = "Signup opens on the linked page.";
      btn.addEventListener("click", () => {
        window.open(url, "_blank", "noopener,noreferrer");
      });
    }
  }

  function bind() {
    $("board-tabs").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-board]");
      if (!btn) return;
      state.board = btn.dataset.board;
      state.sortKey = "rank";
      state.sortDir = "asc";
      state.page = 1;
      document.querySelectorAll("#board-tabs .tab").forEach((el) => el.classList.toggle("is-on", el === btn));
      renderBoard();
    });
    $("climber-tabs").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-climber]");
      if (!btn) return;
      state.climber = btn.dataset.climber;
      document.querySelectorAll("#climber-tabs .tab").forEach((el) => el.classList.toggle("is-on", el === btn));
      renderClimbers();
    });
    $("search").addEventListener("input", (e) => {
      state.query = e.target.value;
      state.page = 1;
      renderBoard();
    });
    document.querySelector("#leaderboards thead").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-sort]");
      if (!btn) return;
      const key = btn.dataset.sort;
      if (state.sortKey === key) {
        state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
      } else {
        state.sortKey = key;
        state.sortDir = key === "name" || key === "rank" ? "asc" : "desc";
      }
      state.page = 1;
      renderBoard();
    });
    $("prev-page").addEventListener("click", () => {
      state.page -= 1;
      renderBoard();
    });
    $("next-page").addEventListener("click", () => {
      state.page += 1;
      renderBoard();
    });
  }

  async function main() {
    applyName();
    setupNewsletter();
    bind();
    try {
      state.data = await loadData();
      renderHeadlines(state.data);
      renderClimbers();
      renderBoard();
      renderRoles(state.data);
      renderTrends(state.data);
    } catch (err) {
      $("updated").textContent = "Could not load stats";
      $("status-line").textContent = "The latest snapshot JSON is unavailable. Try again after the daily pull commits site data.";
      console.error(err);
    }
  }

  main();
})();

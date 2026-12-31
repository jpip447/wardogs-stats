(() => {
  const cfg = window.WARDOGS_STATS || {};
  const SITE_NAME = cfg.name || "WARDOGS Stats Weekly";
  const PAGE_SIZE = 50;
  const RANK_INDEX = { level: 7, xp: 8, cash: 9, gold: 10, unlocks: 11 };
  const VALUE_INDEX = { name: 0, level: 2, xp: 3, cash: 4, gold: 5, unlocks: 6 };

  const ROLE_COLORS = {
    assault: "#f0b429",
    medic: "#6cb6ff",
    recon: "#b6f25c",
    support: "#ff9f6c",
    driver: "#d7a6ff",
    pilot: "#7ee0d6",
  };

  const state = {
    data: null,
    roles: null,
    board: "level",
    query: "",
    sortKey: "rank",
    sortDir: "asc",
    page: 1,
    climber: "level",
    role: "assault",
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

  function fmtLevel(n) {
    if (n === null || n === undefined || Number.isNaN(n)) return "—";
    const value = Number(n);
    return Number.isInteger(value) ? String(value) : value.toFixed(1);
  }

  function fmtPct(n) {
    if (n === null || n === undefined || Number.isNaN(n)) return "—";
    const value = Number(n);
    return `${value >= 10 ? value.toFixed(1) : value.toFixed(1)}%`;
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

  async function loadFirst(urls) {
    let lastError = null;
    for (const url of urls) {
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

  async function loadData() {
    const local = "./data/site.json";
    const remote = cfg.dataUrl;
    const order = isLocalHost() ? [local, remote] : [remote, local];
    return loadFirst(order);
  }

  async function loadRoles() {
    const local = "./data/roles.json";
    const remote = cfg.rolesUrl;
    const order = isLocalHost() ? [local, remote] : [remote, local];
    return loadFirst(order);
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
        const dots = s.points
          .map((v, i) => (v == null || n > 1 ? "" : `<circle cx="${x(i, n).toFixed(1)}" cy="${y(v).toFixed(1)}" r="4.2" fill="${s.color}"></circle>`))
          .join("");
        return `<path d="${d}" fill="none" stroke="${s.color}" stroke-width="2.4"></path>${dots}`;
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

  function nicePctMax(peak) {
    if (peak <= 5) return 5;
    if (peak <= 10) return 10;
    if (peak <= 20) return 20;
    if (peak <= 25) return 25;
    if (peak <= 40) return 40;
    if (peak <= 50) return 50;
    return Math.ceil(peak / 10) * 10;
  }

  function markerLevel(value) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return null;
    return Number(value);
  }

  function placeCallouts(markers, leftBound, rightBound, rowCount) {
    const placed = [];
    const ordered = markers.slice().sort((a, b) => a.x - b.x || a.order - b.order);
    const rows = rowCount || 5;
    for (const marker of ordered) {
      const width = marker.width || Math.max(58, marker.label.length * 6.6);
      let chosen = null;
      for (let row = 0; row < rows; row += 1) {
        let left = marker.x - width / 2;
        if (left < leftBound) left = leftBound;
        if (left + width > rightBound) left = rightBound - width;
        const overlap = placed.some((item) => (
          item.row === row
          && left < item.left + item.width + 8
          && item.left < left + width + 8
        ));
        if (!overlap) {
          chosen = { ...marker, row, left, width };
          break;
        }
      }
      if (!chosen) {
        const left = Math.min(Math.max(marker.x - width / 2, leftBound), rightBound - width);
        chosen = { ...marker, row: rows - 1, left, width };
      }
      placed.push(chosen);
    }
    return placed;
  }

  function layoutHistCallouts(svg, markers, leftBound, rightBound) {
    const nodes = markers.map((marker) => svg.querySelector(`[data-callout="${marker.key}"]`)).filter(Boolean);
    const measured = markers.map((marker, i) => {
      const node = nodes[i];
      const box = node ? node.getBBox() : null;
      return { ...marker, width: box ? Math.ceil(box.width) + 2 : marker.label.length * 6.6 };
    });
    const placed = placeCallouts(measured, leftBound, rightBound, 5);
    placed.forEach((marker) => {
      const group = svg.querySelector(`[data-callout-group="${marker.key}"]`);
      if (!group) return;
      const text = group.querySelector("text");
      const stem = group.querySelector("[data-stem]");
      const yLabel = 16 + marker.row * 18;
      text.setAttribute("x", (marker.left + marker.width / 2).toFixed(1));
      text.setAttribute("y", yLabel.toFixed(1));
      if (stem) {
        stem.setAttribute("x1", marker.x.toFixed(1));
        stem.setAttribute("x2", marker.x.toFixed(1));
        stem.setAttribute("y1", (yLabel + 3).toFixed(1));
      }
    });
    return placed;
  }

  function hideHistTip(el) {
    const tip = el.querySelector(".hist-tip");
    if (tip) tip.hidden = true;
    el.querySelectorAll(".hist-bar.is-on").forEach((bar) => bar.classList.remove("is-on"));
  }

  function showHistTip(el, bar, clientX, clientY) {
    const tip = el.querySelector(".hist-tip");
    if (!tip || !bar) return;
    el.querySelectorAll(".hist-bar.is-on").forEach((node) => node.classList.remove("is-on"));
    bar.classList.add("is-on");
    const range = bar.dataset.range;
    const pct = bar.dataset.pct;
    const count = bar.dataset.count;
    tip.hidden = false;
    tip.innerHTML = `<strong>Levels ${escapeHtml(range)}</strong>${escapeHtml(pct)} of players · ${escapeHtml(count)}`;
    const box = el.getBoundingClientRect();
    const tipBox = tip.getBoundingClientRect();
    let left = clientX - box.left + 12;
    let top = clientY - box.top - tipBox.height - 10;
    if (left + tipBox.width > box.width - 8) left = box.width - tipBox.width - 8;
    if (left < 8) left = 8;
    if (top < 8) top = clientY - box.top + 16;
    tip.style.left = `${left}px`;
    tip.style.top = `${top}px`;
  }

  function bindHistChart(el) {
    if (el.dataset.bound === "1") return;
    el.dataset.bound = "1";
    const point = (event) => {
      const touch = event.changedTouches && event.changedTouches[0];
      return {
        x: touch ? touch.clientX : event.clientX,
        y: touch ? touch.clientY : event.clientY,
      };
    };
    el.addEventListener("pointermove", (event) => {
      const bar = event.target.closest(".hist-bar");
      if (!bar) return;
      showHistTip(el, bar, event.clientX, event.clientY);
    });
    el.addEventListener("pointerleave", () => hideHistTip(el));
    el.addEventListener("click", (event) => {
      const bar = event.target.closest(".hist-bar");
      if (!bar) {
        hideHistTip(el);
        return;
      }
      const pos = point(event);
      showHistTip(el, bar, pos.x, pos.y);
    });
  }

  function renderRoleHistogram(el, bins, stats, role) {
    bindHistChart(el);
    if (!bins.length) {
      el.innerHTML = `<p class="empty">Role sample is not in this snapshot.</p>`;
      return;
    }
    const w = 390;
    const h = 360;
    const pad = { l: 42, r: 12, t: 108, b: 44 };
    const innerW = w - pad.l - pad.r;
    const innerH = h - pad.t - pad.b;
    const axisMin = 0;
    const axisMax = Math.max(...bins.map((bin) => Number(bin.max) || 0), markerLevel(stats.max) || 0, 1);
    const span = Math.max(axisMax - axisMin + 1, 1);
    const peakPct = Math.max(...bins.map((bin) => Number(bin.pct) || 0), 1);
    const yMax = nicePctMax(peakPct);
    const xAt = (level) => pad.l + ((level - axisMin) / span) * innerW;
    const yAt = (pct) => pad.t + innerH - (pct / yMax) * innerH;
    const color = ROLE_COLORS[role] || "#f0b429";
    const ticks = [];
    const tickStep = yMax <= 10 ? 2.5 : yMax <= 25 ? 5 : 10;
    for (let pct = 0; pct <= yMax + 0.001; pct += tickStep) ticks.push(pct);
    const grid = ticks.map((pct) => {
      const y = yAt(pct);
      return `<line x1="${pad.l}" y1="${y.toFixed(1)}" x2="${(w - pad.r).toFixed(1)}" y2="${y.toFixed(1)}" stroke="#2a3542" stroke-width="1"></line>
        <text x="${pad.l - 6}" y="${(y + 3.5).toFixed(1)}" fill="#93a1b0" font-size="11" text-anchor="end">${pct}%</text>`;
    }).join("");
    const xLabels = [];
    const labelStep = axisMax > 80 ? 20 : 10;
    for (let level = 0; level <= axisMax; level += labelStep) xLabels.push(level);
    if (xLabels[xLabels.length - 1] !== axisMax) xLabels.push(axisMax);
    const xAxis = xLabels.map((level) => {
      const x = xAt(level + 0.5);
      return `<text x="${x.toFixed(1)}" y="${h - 16}" fill="#93a1b0" font-size="11" text-anchor="middle">${level}</text>`;
    }).join("");
    const bars = bins.map((bin, i) => {
      const lo = Number(bin.min);
      const hi = Number(bin.max);
      const x = xAt(lo);
      const width = Math.max(1.4, xAt(hi + 1) - x - 1.1);
      const pct = Number(bin.pct) || 0;
      const y = yAt(pct);
      const height = Math.max(pct > 0 ? 1.5 : 0, pad.t + innerH - y);
      const range = bin.bucket || (lo === hi ? String(lo) : `${lo}-${hi}`);
      return `<rect class="hist-bar" data-bin="${i}" data-range="${escapeHtml(range)}" data-pct="${escapeHtml(fmtPct(pct))}" data-count="${escapeHtml(fmt(bin.players))} players" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${width.toFixed(1)}" height="${height.toFixed(1)}" rx="1.5" fill="${color}" opacity="0.88"></rect>`;
    }).join("");
    const rawMarkers = [
      { key: "min", order: 0, value: markerLevel(stats.min), label: `Min ${fmtLevel(stats.min)}` },
      { key: "p25", order: 1, value: markerLevel(stats.p25), label: `P25 Lv ${fmtLevel(stats.p25)}` },
      { key: "median", order: 2, value: markerLevel(stats.median ?? stats.p50), label: `Median Lv ${fmtLevel(stats.median ?? stats.p50)}` },
      { key: "p75", order: 3, value: markerLevel(stats.p75), label: `P75 Lv ${fmtLevel(stats.p75)}` },
      { key: "max", order: 4, value: markerLevel(stats.max), label: `Max ${fmtLevel(stats.max)}` },
    ].filter((marker) => marker.value != null);
    const markers = rawMarkers.map((marker) => ({
      ...marker,
      x: xAt(marker.value + 0.5),
    }));
    const markerSvg = markers.map((marker) => {
      return `<g class="hist-marker" data-callout-group="${marker.key}">
        <line x1="${marker.x.toFixed(1)}" y1="${(pad.t - 4).toFixed(1)}" x2="${marker.x.toFixed(1)}" y2="${(pad.t + innerH).toFixed(1)}" stroke="#ffd36a" stroke-width="1.2" stroke-dasharray="3 3"></line>
        <line data-stem="1" x1="${marker.x.toFixed(1)}" y1="18" x2="${marker.x.toFixed(1)}" y2="${(pad.t - 4).toFixed(1)}" stroke="#ffd36a" stroke-width="1"></line>
        <text data-callout="${marker.key}" x="${marker.x.toFixed(1)}" y="16" fill="#ffd36a" font-size="12" font-weight="700" text-anchor="middle">${escapeHtml(marker.label)}</text>
      </g>`;
    }).join("");
    el.innerHTML = `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${escapeHtml(role)} level histogram as a share of players">
      ${grid}
      <line x1="${pad.l}" y1="${pad.t}" x2="${pad.l}" y2="${(pad.t + innerH).toFixed(1)}" stroke="#3a4756" stroke-width="1.2"></line>
      <line x1="${pad.l}" y1="${(pad.t + innerH).toFixed(1)}" x2="${(w - pad.r).toFixed(1)}" y2="${(pad.t + innerH).toFixed(1)}" stroke="#3a4756" stroke-width="1.2"></line>
      ${bars}
      ${markerSvg}
      ${xAxis}
      <text x="${(pad.l + innerW / 2).toFixed(1)}" y="${h - 3}" fill="#93a1b0" font-size="11" text-anchor="middle">Role level</text>
      <text x="12" y="${(pad.t + innerH / 2).toFixed(1)}" fill="#93a1b0" font-size="11" text-anchor="middle" transform="rotate(-90 12 ${(pad.t + innerH / 2).toFixed(1)})">% of players</text>
    </svg>
    <div class="hist-tip" hidden></div>`;
    const svg = el.querySelector("svg");
    if (svg) layoutHistCallouts(svg, markers, 4, w - 4);
  }

  function renderWeeklyRoles() {
    const data = state.roles;
    if (!data) return;
    const role = state.role;
    const stats = (data.roles || {})[role] || {};
    const season = (data.seasons || []).find((s) => s.id === data.currentSeasonId);
    const bits = [
      `${fmt(data.fetched || data.playerCount)} tracked players with role levels`,
      data.date ? `snapshot ${data.date}` : null,
      season ? `${season.name} started ${season.start}` : null,
      (data.highestMedianRoles && data.highestMedianRoles.length)
        ? `highest median: ${data.highestMedianRoles.join(" / ")}`
        : (data.highestMedianRole ? `highest median: ${data.highestMedianRole}` : null),
    ].filter(Boolean);
    $("roles-weekly-note").textContent = bits.join(" · ");
    $("role-stats").innerHTML = [
      ["P25", stats.p25],
      ["Median", stats.median ?? stats.p50],
      ["P75", stats.p75],
      ["Max", stats.max],
    ].map(([label, value]) => `<article class="stat"><span>${label}</span><strong>${fmtLevel(value)}</strong></article>`).join("");

    const top = ((data.topByRole || {})[role]) || [];
    $("role-top").innerHTML = top.length
      ? top.map((row) => `<li>
          <span class="place">${row.rank}</span>
          <span>
            <strong>${escapeHtml(row.name)}</strong>
            <span class="player-id">Overall ${fmt(row.overall)}</span>
          </span>
          <span class="gain">Lv ${fmt(row.level)}</span>
        </li>`).join("")
      : `<li class="empty">No role leaders in this snapshot.</li>`;

    const hist = ((data.histograms || {})[role]) || [];
    renderRoleHistogram($("role-hist"), hist, stats, role);

    const trend = data.medianTrend || [];
    $("role-trend-note").textContent = trend.length < 2
      ? "Only one weekly snapshot is stored so far. The Sunday pull will fill in this trend."
      : `${trend.length} weekly snapshots on file.`;
    renderRoleTrend(trend, data.seasons || []);

    const wow = data.weekOverWeek || {};
    const flag = data.possibleNewSeason || {};
    let wowText = wow.ready
      ? `Week-over-week from ${wow.fromDate || "the previous snapshot"}.`
      : (wow.reason || "Week-over-week changes appear after the next weekly snapshot.");
    if (wow.ready && (wow.newTop10Overall || []).length) {
      wowText += ` New overall top 10: ${wow.newTop10Overall.map((p) => p.name).join(", ")}.`;
    }
    $("role-wow-note").textContent = wowText;
    const existing = document.getElementById("season-flag");
    if (existing) existing.remove();
    if (flag.flagged) {
      $("roles-weekly").insertAdjacentHTML(
        "beforeend",
        `<p class="season-flag" id="season-flag">Possible new season: ${escapeHtml(flag.reason || "Steam news mentioned a season or update.")}</p>`
      );
    }
  }

  function renderRoleTrend(trend, seasons) {
    const el = $("role-trend-chart");
    const roles = Object.keys(ROLE_COLORS);
    const series = roles.map((role) => ({
      color: ROLE_COLORS[role],
      points: trend.map((p) => p[role]),
    }));
    lineChart(el, series, trend.map((p) => (p.date || "").slice(5)));
    if (!trend.length) return;
    const dates = trend.map((p) => p.date).filter(Boolean);
    const first = dates[0];
    const last = dates[dates.length - 1];
    const markers = (seasons || []).filter((s) => s.start && s.start >= first && s.start <= last);
    const svg = el.querySelector("svg");
    if (svg && markers.length && dates.length) {
      const w = 640;
      const padL = 58;
      const padR = 12;
      const innerW = w - padL - padR;
      markers.forEach((season) => {
        const idx = dates.findIndex((d) => d >= season.start);
        const i = idx < 0 ? dates.length - 1 : idx;
        const x = padL + (dates.length <= 1 ? innerW / 2 : (i / (dates.length - 1)) * innerW);
        svg.insertAdjacentHTML(
          "beforeend",
          `<line x1="${x.toFixed(1)}" y1="16" x2="${x.toFixed(1)}" y2="160" stroke="#f0b429" stroke-dasharray="4 4" stroke-width="1.4"></line>
           <text x="${(x + 4).toFixed(1)}" y="28" fill="#ffd36a" font-size="10">${escapeHtml(season.name || "Season")}</text>`
        );
      });
    }
    el.insertAdjacentHTML(
      "beforeend",
      `<div class="legend">${roles.map((role) => `<span><i style="background:${ROLE_COLORS[role]}"></i>${role}</span>`).join("")}</div>`
    );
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
    $("role-tabs").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-role]");
      if (!btn) return;
      state.role = btn.dataset.role;
      document.querySelectorAll("#role-tabs .tab").forEach((el) => el.classList.toggle("is-on", el === btn));
      renderWeeklyRoles();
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
    try {
      state.roles = await loadRoles();
      renderWeeklyRoles();
    } catch (err) {
      $("roles-weekly-note").textContent = "The weekly role snapshot is not available yet. It lands after the Sunday role pull.";
      console.error(err);
    }
  }

  main();
})();

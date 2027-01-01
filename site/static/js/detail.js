/* Aircraft detail renderer — static/js/detail.js.
   Self-contained (no Chart.js / Leaflet / site.js). Reads the embedded JSON in
   #ac-data and renders identity, classification, evidence, activity stats and
   the event timeline into #detail. */
(function () {
  "use strict";

  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        if (k === "class") node.className = attrs[k];
        else node.setAttribute(k, attrs[k]);
      });
    }
    (children || []).forEach(function (c) {
      if (c === null || c === undefined) return;
      node.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    });
    return node;
  }

  function fmt(n) {
    if (n === null || n === undefined || n === "") return "—";
    return Number(n).toLocaleString("en-GB");
  }

  function dt(ts) {
    if (!ts) return "—";
    try {
      return new Date(ts * 1000).toISOString().replace("T", " ").slice(0, 16) + "Z";
    } catch {
      return String(ts);
    }
  }

  function stat(k, v) {
    return el("div", { class: "stat" }, [
      el("div", { class: "k" }, [k]),
      el("div", { class: "v" }, [v])
    ]);
  }

  var TYPE_LABEL = {
    test_flight_candidate: "Test-flight candidate",
    beluga_movement: "Beluga movement",
    repeated_activity: "Repeated activity",
    first_observation: "First observation"
  };

  // UTC days, Monday first. Keep quarter boundaries explicit so the same
  // calendar can wrap to one column on a phone without horizontal scrolling.
  function calendarDays(year, events) {
    const byDate = new Map();
    for (const event of events) {
      if (!byDate.has(event.date)) byDate.set(event.date, []);
      byDate.get(event.date).push(event);
    }
    const days = [];
    let week;
    for (let t = Date.UTC(year, 0, 1); t < Date.UTC(year + 1, 0, 1); t += 86400000) {
      const date = new Date(t);
      const key = date.toISOString().slice(0, 10);
      const month = date.getUTCMonth();
      const weekday = (date.getUTCDay() + 6) % 7;
      if (month % 3 === 0 && date.getUTCDate() === 1) week = 0;
      else if (weekday === 0) week++;
      days.push({ key, month, weekday, week, events: byDate.get(key) || [] });
    }
    return days;
  }

  function eventList(rows) {
    const list = el("ul", { class: "timeline" });
    for (const ev of rows) {
      list.appendChild(el("li", {}, [
        el("div", { class: "t-date" }, [ev.date || ""]),
        el("div", { class: "t-type t-type-" + (ev.type || "") },
          [TYPE_LABEL[ev.type] || ev.type || "event"]),
        el("div", { class: "t-meta" }, [
          (ev.callsign ? ev.callsign + " · " : "") + fmt(ev.points) + " pts" +
          (ev.min_dist_km != null ? " · " + ev.min_dist_km.toFixed(2) + " km" : "")
        ])
      ]));
    }
    return list;
  }

  function eventCalendar(host, ordered) {
    const results = el("div", { class: "day-results" });
    const status = el("span", { role: "status" });
    const reset = el("button", { type: "button" }, ["All dates"]);
    const heading = el("div", { class: "day-heading" }, [status, reset]);
    let selected;
    function show(day) {
      if (selected) selected.setAttribute("aria-pressed", "false");
      reset.hidden = !day;
      if (day) {
        status.textContent = day.key + " · " + countLabel(day.events.length);
        results.replaceChildren(eventList(day.events));
      } else {
        status.textContent = "Latest events";
        results.replaceChildren(eventList(ordered.slice(0, 5)));
        if (ordered.length > 5) {
          results.appendChild(el("details", {}, [
            el("summary", {}, ["Earlier events (" + (ordered.length - 5) + ")"]),
            eventList(ordered.slice(5))
          ]));
        }
      }
    }
    function countLabel(n) {
      return n + (n === 1 ? " event" : " events");
    }
    reset.onclick = function () {
      show(null);
      selected.focus();
      selected.scrollIntoView({ block: "nearest" });
    };
    const years = [...new Set(ordered.map(e => e.date)
      .filter(d => /^[1-9]\d{3}-\d{2}-\d{2}$/.test(d) && Number.isFinite(Date.parse(d)) &&
        new Date(d).toISOString().slice(0, 10) === d)
      .map(d => d.slice(0, 4)))].sort().reverse();
    if (years.length) {
      const year = el("select", { "aria-label": "Event year" },
        years.map(y => el("option", { value: y }, [y])));
      const total = el("strong");
      const grid = el("div", { class: "heat-grid" });
      const legend = el("div", { class: "heat-key" }, ["Events/day"]);
      ["No record", "1", "2", "3+"].forEach((label, i) => {
        legend.appendChild(el("span", {}, [el("i", { "data-level": i }), label]));
      });
      const panel = el("section", { class: "event-calendar", "aria-label": "Event calendar" }, [
        el("div", { class: "heat-summary" }, [total, years.length > 1 ? year : null]),
        grid, legend,
        el("p", { class: "itin-note" }, [
          "Select a coloured day to see its events (UTC). A blank day may reflect missing coverage."
        ])
      ]);
      host.appendChild(panel);
      function draw() {
        const days = calendarDays(Number(year.value), ordered);
        const active = days.filter(d => d.events.length);
        total.textContent = year.value + " · " + active.length + (active.length === 1 ? " day" : " days") + " with events";
        grid.replaceChildren();
        const buttons = [];
        let quarter;
        for (const day of days) {
          if (day.week === 0 && day.key.endsWith("-01")) {
            quarter = el("div", { class: "heat-quarter" });
            grid.appendChild(quarter);
            ["Mon", "Wed", "Fri", "Sun"].forEach((name, i) => {
              quarter.appendChild(el("span", { style: "grid-area:" + (2 + i * 2) + "/1" }, [name]));
            });
          }
          const column = day.week + 2;
          if (day.key.endsWith("-01")) {
            const month = new Date(day.key).toLocaleString("en-GB", { month: "short", timeZone: "UTC" });
            quarter.appendChild(el("b", { style: "grid-area:1/" + column + "/2/span 2" }, [month]));
          }
          const n = day.events.length;
          const attrs = {
            style: "grid-area:" + (day.weekday + 2) + "/" + column,
            "data-level": Math.min(n, 3),
            title: day.key + " · " + (n ? countLabel(n) : "No recorded events")
          };
          if (!n) {
            quarter.appendChild(el("i", attrs));
            continue;
          }
          const cell = el("button", { ...attrs, type: "button", "aria-label": attrs.title,
            "aria-pressed": "false", tabindex: "-1" });
          cell.onclick = function () {
            show(day);
            selected = cell;
            cell.setAttribute("aria-pressed", "true");
            if (results.getBoundingClientRect().bottom > window.innerHeight) {
              heading.scrollIntoView({ block: "center" });
            }
          };
          const index = buttons.length;
          cell.onfocus = function () {
            buttons.forEach(b => { b.tabIndex = b === cell ? 0 : -1; });
          };
          cell.onkeydown = function (e) {
            const next = { ArrowLeft: index - 1, ArrowRight: index + 1,
              Home: 0, End: buttons.length - 1 }[e.key];
            if (next !== undefined) {
              e.preventDefault();
              if (buttons[next]) buttons[next].focus();
            }
          };
          buttons.push(cell);
          quarter.appendChild(cell);
        }
        buttons[buttons.length - 1].tabIndex = 0;
      }
      year.onchange = function () { show(null); draw(); };
      draw();
    }
    host.append(heading, results);
    show(null);
  }

  function render() {
    var host = document.getElementById("detail");
    var dataEl = document.getElementById("ac-data");
    if (!host) return;
    var data;
    try {
      data = JSON.parse(dataEl.textContent);
    } catch {
      host.appendChild(el("p", { class: "empty" }, ["Could not parse aircraft data."]));
      return;
    }
    var a = data.aircraft || {};
    var events = data.events || [];

    // --- header ---
    var header = el("div", { class: "ad-header" });
    header.appendChild(el("h1", { class: "ad-title" }, [
      el("span", { class: "ad-reg" }, [a.registration || "Unidentified airframe"]),
      a.actype ? el("span", { class: "ad-type" }, [a.actype]) : null
    ]));
    var conf = (a.confidence || "UNKNOWN").toUpperCase();
    header.appendChild(el("div", { class: "ad-badges" }, [
      el("span", { class: "badge badge-cat" }, [(a.category || "other").replace(/_/g, " ")]),
      el("a", {
        class: "badge badge-conf-" + conf,
        href: "../../methodology/",
        title: "How classification confidence is assigned: " +
          "CONFIRMED = trade-press or registry match, HIGH = strong signal evidence, " +
          "PROBABLE = consistent evidence, POSSIBLE = weak evidence, UNKNOWN = inconclusive. " +
          "Opens the methodology."
      }, ["Classification · " + conf])
    ]));
    var calls = (a.callsigns || "").split("|").filter(Boolean).slice(0, 6).join(", ");
    header.appendChild(el("div", { class: "ad-hex" }, [
      "ICAO " + (a.icao || "?") + (calls ? " · " + calls : "")
    ]));
    // Trade-press first flight (Phil's Airline Fleet News), when matched.
    if (a.first_flight && a.first_flight.date) {
      header.appendChild(el("div", { class: "ad-firstflight" }, [
        "First flight ",
        el("strong", {}, [a.first_flight.date]),
        (a.first_flight.site ? " · " + a.first_flight.site : ""),
        " (trade press: " + (a.first_flight.source || "") + ")"
      ]));
    }
    host.appendChild(header);

    var itin = data.itinerary;
    var ordered = events.slice().sort(function (x, y) {
      return (y.date || "").localeCompare(x.date || "");
    });
    var tests = new Set(events.filter(function (e) {
      return e.type === "test_flight_candidate" && e.date;
    }).map(function (e) { return e.date; }));
    var latest = ordered[0];
    host.appendChild(el("div", { class: "stats snapshot" }, [
      stat("Last seen · UTC", dt(a.last_ts)),
      stat("First seen · UTC", dt(a.first_ts)),
      stat("Days observed", fmt(a.days_observed)),
      a.category === "beluga" ? stat("Departures", fmt(itin && itin.n_departures))
        : stat("Candidate test days", fmt(tests.size))
    ]));
    if (latest) {
      host.appendChild(el("p", { class: "recent" }, [
        el("strong", {}, ["Latest recorded event · "]),
        latest.date || "Undated", " · ", TYPE_LABEL[latest.type] || latest.type || "Activity",
        latest.callsign ? " · " + latest.callsign : ""
      ]));
    }
    host.appendChild(el("p", { class: "itin-note" }, [
      "ADS-B coverage is incomplete. Observations alone cannot confirm a delivery or a delay."
    ]));
    var evidence = el("details", {}, [el("summary", {}, ["Classification and signal quality"])]);
    if (a.evidence) {
      evidence.appendChild(el("p", { class: "evidence" }, [a.evidence]));
    }
    evidence.appendChild(el("div", { class: "stats" }, [
      stat("Total points", fmt(a.points)),
      stat("Local points", fmt(a.local_points)),
      stat("Min distance", a.min_dist_km != null ? a.min_dist_km.toFixed(2) + " km" : "—"),
      stat("Max altitude", a.max_alt_ft != null ? fmt(a.max_alt_ft) + " ft" : "—")
    ]));

    // --- lifecycle ---
    // Built from the per-aircraft itinerary (computed from full-trace O/D, so
    // destinations outside Toulouse are real observations, not guesses).
    host.appendChild(evidence);
    if (itin) {
      var routesPanel = el("details", { open: "" }, [
        el("summary", {}, ["Activity periods and routes"])
      ]);
      host.appendChild(routesPanel);
      var mapSvg = renderMap(data.map);
      if (mapSvg) routesPanel.appendChild(mapSvg);

      routesPanel.appendChild(el("div", { class: "stats" }, [
        stat("First observed", itin.first_seen || "—"),
        stat("Last observed", itin.last_seen || "—"),
        stat("Active days", fmt(itin.active_days)),
        stat("Lifecycle periods", fmt(itin.n_periods)),
        stat("Departures", fmt(itin.n_departures)),
        stat("Arrivals", fmt(itin.n_arrivals)),
        stat("Airports elsewhere", fmt(itin.n_elsewhere))
      ]));

      // Periods: contiguous spans of activity, split by a configurable gap.
      if (itin.periods && itin.periods.length) {
        var pul = el("ul", { class: "timeline" });
        itin.periods.forEach(function (per) {
          pul.appendChild(el("li", {}, [
            el("div", { class: "t-date" }, [per.start + (per.end !== per.start ? " → " + per.end : "")]),
            el("div", { class: "t-type" }, ["Active period"]),
            el("div", { class: "t-meta" }, [per.days + " active day" + (per.days === 1 ? "" : "s")])
          ]));
        });
        routesPanel.appendChild(el("div", { class: "itinerary-block" }, [
          el("h3", { class: "section-sub" }, ["Activity periods"]),
          pul
        ]));
      }

      // Routes: departures and arrivals, most frequent first.
      function airportList(title, obj) {
        var keys = Object.keys(obj || {});
        if (!keys.length) return null;
        var ul2 = el("ul", { class: "airport-list" });
        keys.sort(function (x, y) { return obj[y] - obj[x]; }).slice(0, 12).forEach(function (code) {
          ul2.appendChild(el("li", {}, [
            el("span", { class: "ap-code" }, [code]),
            el("span", { class: "ap-n" }, [obj[code] + "×"])
          ]));
        });
        return el("div", { class: "itinerary-block" }, [
          el("h3", { class: "section-sub" }, [title]),
          ul2
        ]);
      }

      var routes = el("div", { class: "routes-grid" });
      var deps = airportList("Departed from", itin.departure_airports);
      var arrs = airportList("Arrived at", itin.arrival_airports);
      if (deps) routes.appendChild(deps);
      if (arrs) routes.appendChild(arrs);
      if (deps || arrs) routesPanel.appendChild(routes);

      // Observations outside the local airport: the lifecycle element ordinary trackers
      // cannot provide. A missing airport means "not observed", not "never went".
      if (itin.observed_elsewhere && itin.observed_elsewhere.length) {
        routesPanel.appendChild(el("div", { class: "itinerary-block" }, [
          el("h3", { class: "section-sub" }, ["Observed elsewhere"]),
          el("p", { class: "itin-note" }, [
            "Airports this aircraft was seen at outside the local airport. ADS-B coverage " +
            "is incomplete, so an absent airport means it was not observed, not that it never went there."
          ]),
          el("div", { class: "chip-row" }, itin.observed_elsewhere.map(function (code) {
            return el("span", { class: "ap-chip" }, [code]);
          }))
        ]));
      }

      if (itin.callsigns && itin.callsigns.length) {
        routesPanel.appendChild(el("div", { class: "itinerary-block" }, [
          el("h3", { class: "section-sub" }, ["Callsigns observed"]),
          el("div", { class: "chip-row" }, itin.callsigns.map(function (cs) {
            return el("span", { class: "ap-chip" }, [cs]);
          }))
        ]));
      }
    }

    // --- related aircraft + compare ---
    var related = data.related || [];
    if (related.length) {
      host.appendChild(el("h2", { class: "section-title" }, ["Other " + (a.actype || "aircraft") + " at this site"]));
      var relRow = el("div", { class: "chip-row related-row" });
      related.forEach(function (r) {
        relRow.appendChild(el("a", { class: "ap-chip", href: r.icao + "/" },
          [r.registration || ("ICAO " + r.icao)]));
      });
      relRow.appendChild(el("a", { class: "ap-chip compare-chip",
        href: "../../aircraft/#compare-two-aircraft" }, ["Compare aircraft →"]));
      host.appendChild(relRow);
    }

    // --- event timeline ---
    host.appendChild(el("h2", { class: "section-title" },
      ["Event timeline (" + events.length + ")"]));
    if (!events.length) {
      host.appendChild(el("p", { class: "empty" }, [
        "No events recorded for this aircraft in the processed window."
      ]));
    } else {
      eventCalendar(host, ordered);
    }
  }

  // Route map: equirectangular projection auto-fitted to the observed airports,
  // with a simplified world coastline (world-outline.js) for geographic context.
  function renderMap(map) {
    if (!map || !map.points || !map.points.length) return null;
    var pts = map.points;
    // Project to SVG space: x = lon, y = -lat (north up), matching the outline.
    var proj = pts.map(function (p) { return { x: p.lon, y: -p.lat, p: p }; });
    var minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    proj.forEach(function (q) {
      if (q.x < minX) minX = q.x;
      if (q.x > maxX) maxX = q.x;
      if (q.y < minY) minY = q.y;
      if (q.y > maxY) maxY = q.y;
    });
    // Pad the viewport; enforce a minimum span so a single airport does not
    // zoom to a single point. Keep the aspect from the data.
    var spanX = Math.max(maxX - minX, 6), spanY = Math.max(maxY - minY, 6);
    var padX = spanX * 0.25 + 1, padY = spanY * 0.25 + 1;
    var vbX = minX - padX, vbY = minY - padY;
    var vbW = spanX + 2 * padX, vbH = spanY + 2 * padY;
    var NS = "http://www.w3.org/2000/svg";
    function svgEl(tag, attrs) {
      var n = document.createElementNS(NS, tag);
      if (attrs) Object.keys(attrs).forEach(function (k) { n.setAttribute(k, attrs[k]); });
      return n;
    }
    var svg = svgEl("svg", {
      class: "route-map", viewBox: vbX + " " + vbY + " " + vbW + " " + vbH,
      role: "img", "aria-label": "Map of airports this aircraft was observed at",
      preserveAspectRatio: "xMidYMid meet"
    });
    // Stroke widths in data units so they stay visible at any zoom.
    var unit = Math.max(vbW, vbH) / 300;
    if (window.WORLD_OUTLINE) {
      svg.appendChild(svgEl("path", {
        d: window.WORLD_OUTLINE, class: "map-land",
        "stroke-width": unit * 0.6, fill: "none"
      }));
    }
    var home = null;
    proj.forEach(function (q) { if (q.p.home) home = q; });
    // Routes from the home field to every other observed airport.
    if (home) {
      proj.forEach(function (q) {
        if (q === home) return;
        svg.appendChild(svgEl("line", {
          x1: home.x, y1: home.y, x2: q.x, y2: q.y,
          class: "map-route", "stroke-width": unit * 0.5
        }));
      });
    }
    proj.forEach(function (q) {
      var total = (q.p.dep || 0) + (q.p.arr || 0);
      var r = unit * (q.p.home ? 3.2 : 1.6 + Math.min(Math.sqrt(total), 12) * 0.25);
      svg.appendChild(svgEl("circle", {
        cx: q.x, cy: q.y, r: r,
        class: q.p.home ? "map-dot map-home" : "map-dot"
      }));
      var label = svgEl("text", {
        x: q.x, y: q.y - r - unit * 1.2, class: "map-label",
        "text-anchor": "middle", "font-size": unit * 3.4
      });
      label.textContent = q.p.icao;
      svg.appendChild(label);
    });
    var wrap = el("div", { class: "route-map-wrap" });
    wrap.appendChild(svg);
    var note = el("p", { class: "itin-note" }, [
      "Observed airports, projected equirectangularly. Dot size reflects departure " +
      "and arrival counts. ADS-B coverage is incomplete; a missing airport was not " +
      "necessarily never visited."]);
    wrap.appendChild(note);
    return wrap;
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { calendarDays, renderMap };
    return;
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", render);
  } else {
    render();
  }
})();

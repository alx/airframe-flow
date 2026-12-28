// Display geometry only. Points are projected world pixels at the current zoom.
var TrackLanes = (function () {
  "use strict";

  function colors(ids) {
    var palette = ["#d81b53", "#1466d5", "#008564", "#ed6800", "#813ac3",
      "#008ca9", "#c39400", "#324577", "#be358f", "#609321", "#a24429", "#635cea"];
    var result = new Map();
    Array.from(new Set(ids)).sort().forEach(function (id, i) {
      result.set(id, palette[i] || "hsl(" + (i * 137.508 % 360) + ", 74%, 41%)");
    });
    return result;
  }

  // Resample independently of ADS-B reporting cadence. Limit expansion for
  // long flight segments when zoomed all the way in.
  function sample(points) {
    var out = [points[0]];
    for (var i = 1; i < points.length; i++) {
      var a = points[i - 1], b = points[i];
      var dx = b.x - a.x, dy = b.y - a.y;
      var steps = Math.min(64, Math.ceil(Math.hypot(dx, dy) / 5));
      for (var j = 1; j <= steps; j++) {
        out.push({x: a.x + dx * j / steps, y: a.y + dy * j / steps});
      }
    }
    return out;
  }

  function layout(routes) {
    var grid = new Map();
    var lines = routes.map(function (route) {
      var points = sample(route.points);
      return points.map(function (p, i) {
        var a = points[Math.max(0, i - 2)], b = points[Math.min(points.length - 1, i + 2)];
        var dx = b.x - a.x, dy = b.y - a.y;
        var length = Math.hypot(dx, dy);
        // Give opposite travel directions the same lane ordering.
        if (dx < 0 || (!dx && dy < 0)) length *= -1;
        var s = {id: route.id, x: p.x, y: p.y, nx: length ? -dy / length : 0,
          ny: length ? dx / length : 0, col: Math.floor(p.x / 8), row: Math.floor(p.y / 8)};
        var key = s.col + "," + s.row;
        if (!grid.has(key)) grid.set(key, []);
        grid.get(key).push(s);
        return s;
      });
    });

    function offset(p) {
      var peers = new Map();
      for (var x = p.col - 1; x <= p.col + 1; x++) {
        for (var y = p.row - 1; y <= p.row + 1; y++) {
          var cell = grid.get(x + "," + y);
          if (!cell) continue;
          cell.forEach(function (q) {
            if (p.id === q.id || Math.abs(p.nx * q.nx + p.ny * q.ny) < 0.94) return;
            var dx = q.x - p.x, dy = q.y - p.y, d = dx * dx + dy * dy;
            if (d < 64 && (!peers.has(q.id) || peers.get(q.id).d > d)) {
              peers.set(q.id, {d: d, across: dx * p.nx + dy * p.ny});
            }
          });
        }
      }
      var rank = 0, sum = 0;
      peers.forEach(function (q, id) {
        if (id < p.id) rank++;
        sum += q.across;
      });
      var spacing = Math.min(6, 32 / (peers.size + 1));
      var shift = sum / (peers.size + 1) + spacing * (rank - peers.size / 2);
      return {x: shift * p.nx, y: shift * p.ny};
    }

    return lines.map(function (line) {
      var shifts = line.map(offset);
      // Taper into shared corridors without smoothing across archive gaps.
      var lane = line.map(function (p, i) {
        var x = 0, y = 0;
        for (var j = -2; j <= 2; j++) {
          var s = shifts[Math.max(0, Math.min(line.length - 1, i + j))];
          x += s.x * (3 - Math.abs(j));
          y += s.y * (3 - Math.abs(j));
        }
        return {x: p.x + x / 9, y: p.y + y / 9};
      });
      // Round tight corners while keeping each segment's two ends fixed.
      return lane.map(function (p, i) {
        if (!i || i === lane.length - 1) return p;
        var a = lane[i - 1], b = lane[i + 1];
        if (Math.hypot(a.x - b.x, a.y - b.y) > 12) return p;
        return {x: (a.x + 2 * p.x + b.x) / 4, y: (a.y + 2 * p.y + b.y) / 4};
      });
    });
  }
  // Use displacement within a continuous segment. Summing jitter or joining
  // fixes across reception gaps can turn parked aircraft into apparent routes.
  function hasMovement(aircraft) {
    return aircraft.paths.some(function (path) {
      if (path.length < 2) return false;
      var start = path[0], scale = Math.cos(start[1] * Math.PI / 180);
      return path.some(function (fix) {
        return Math.hypot((fix[0] - start[0]) * scale, fix[1] - start[1]) * 111195 >= 100;
      });
    });
  }

  // Bound initial downloads on sparse sites. Keep the latest available day
  // if none of the last seven archive entries contains a visible track.
  async function openingDay(days, load, cancelled) {
    var latest = null;
    for (var i = days.length - 1; i >= Math.max(0, days.length - 7); i--) {
      if (cancelled()) return null;
      var entry = days[i];
      var data;
      try { data = await load(entry.date); }
      catch (error) { continue; }
      var result = {date: entry.date, data: data};
      if (!latest) latest = result;
      if ((data.ground || []).some(hasMovement)) return result;
    }
    return latest;
  }

  return {colors: colors, layout: layout, hasMovement: hasMovement, openingDay: openingDay};
})();
if (typeof module !== "undefined") module.exports = TrackLanes;

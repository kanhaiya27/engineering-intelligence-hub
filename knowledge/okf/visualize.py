"""
Static OKF bundle visualizer (WORK_PLAN C47): one self-contained HTML file.

    python -m scripts.okf_produce visualize --bundle eih --out okf_eih.html

The page draws the concept graph (nodes = concepts, edges = resolved Markdown links, §6.1),
coloured by type and sized by degree; click a node (or search) to read the concept. It needs no
backend and makes no network request: the data is embedded, there is no external script, style,
font or image, and a Content-Security-Policy of ``default-src 'none'`` forbids any fetch.

Bundle text is untrusted. It is embedded as JSON with ``<``, ``>``, ``&`` and the JS line
separators escaped (so it cannot close the ``<script>`` element), and the page only ever puts it
into the DOM through ``textContent``, never as HTML.
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any, Dict, List

from knowledge.okf.bundle import OKFBundle

MAX_BODY_CHARS = 20_000


def graph_data(bundle: OKFBundle, title: str, max_body_chars: int = MAX_BODY_CHARS) -> Dict[str, Any]:
    ids = sorted(bundle.concepts)
    pos = {cid: i for i, cid in enumerate(ids)}
    edges = [[pos[a], pos[b]] for a, b in bundle.concept_edges() if a in pos and b in pos]
    degree = Counter()
    for a, b in edges:
        degree[a] += 1
        degree[b] += 1
    nodes: List[Dict[str, Any]] = []
    for i, cid in enumerate(ids):
        c = bundle.concepts[cid]
        body = c.doc.body
        if len(body) > max_body_chars:
            body = body[:max_body_chars] + f"\n\n[… {len(c.doc.body) - max_body_chars} more characters in {cid}.md]"
        nodes.append({
            "id": cid, "title": c.title, "type": c.doc.type or "(none)", "description": c.doc.description,
            "trust": c.doc.trust_tier, "status": c.doc.status, "stale": c.doc.is_stale(),
            "generated_by": c.doc.generated_by, "generated_at": c.doc.generated_at,
            "resource": str(c.doc.frontmatter.get("resource") or ""), "tags": c.doc.tags,
            "group": cid.split("/", 1)[0], "degree": degree[i], "body": body,
        })
    return {"title": title, "concepts": len(nodes), "links": len(edges),
            "content_hash": bundle.content_hash(), "nodes": nodes, "edges": edges}


def _embed_json(data: Any) -> str:
    """JSON safe inside <script type="application/json">: nothing can end the element."""
    s = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (s.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def _html_text(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def render_html(bundle: OKFBundle, title: str) -> str:
    head, tail = _TEMPLATE.split("__DATA__")  # one pass: neither value can inject into the other
    t = _html_text(title)
    return head.replace("__TITLE__", t) + _embed_json(graph_data(bundle, title)) + tail.replace("__TITLE__", t)


_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OKF bundle: __TITLE__</title>
<style>
:root { color-scheme: light dark; --bg:#fbfbfa; --fg:#1d1d1f; --muted:#6b6b70; --line:#d9d9de; --panel:#ffffff; --accent:#2f6fde; }
@media (prefers-color-scheme: dark) { :root { --bg:#16171a; --fg:#e8e8ea; --muted:#9a9aa2; --line:#33343a; --panel:#1e1f23; --accent:#7aa5ff; } }
* { box-sizing: border-box; }
html, body { margin:0; height:100%; background:var(--bg); color:var(--fg); font:14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
#app { display:grid; grid-template-columns: 1fr minmax(320px, 38%); height:100vh; }
#left { position:relative; overflow:hidden; border-right:1px solid var(--line); }
canvas { display:block; width:100%; height:100%; cursor:grab; }
canvas.dragging { cursor:grabbing; }
#bar { position:absolute; top:10px; left:10px; right:10px; display:flex; gap:8px; align-items:center; flex-wrap:wrap; pointer-events:none; }
#bar > * { pointer-events:auto; }
#bar h1 { font-size:15px; margin:0 8px 0 0; background:var(--panel); padding:4px 8px; border:1px solid var(--line); border-radius:6px; }
input[type=search] { font:inherit; padding:5px 8px; border:1px solid var(--line); border-radius:6px; background:var(--panel); color:var(--fg); min-width:220px; }
#legend { position:absolute; bottom:10px; left:10px; background:var(--panel); border:1px solid var(--line); border-radius:6px; padding:6px 8px; font-size:12px; max-width:60%; }
#legend span { display:inline-flex; align-items:center; gap:4px; margin-right:10px; white-space:nowrap; }
#legend i { width:10px; height:10px; border-radius:50%; display:inline-block; }
#right { overflow:auto; padding:16px 20px; background:var(--panel); }
#right h2 { margin:0 0 4px; font-size:18px; }
.muted { color:var(--muted); font-size:12px; }
.badges span { display:inline-block; border:1px solid var(--line); border-radius:10px; padding:0 8px; margin:4px 4px 0 0; font-size:12px; }
.badges .stale { border-color:#c0392b; color:#c0392b; }
pre { white-space:pre-wrap; word-wrap:break-word; font:12.5px/1.5 ui-monospace, Consolas, monospace; background:var(--bg); border:1px solid var(--line); border-radius:6px; padding:10px; }
ul.links { padding-left:18px; } ul.links button { background:none; border:none; color:var(--accent); cursor:pointer; padding:0; font:inherit; text-align:left; }
#results { list-style:none; padding:0; margin:8px 0; } #results button { background:none; border:none; color:var(--accent); cursor:pointer; font:inherit; padding:2px 0; text-align:left; }
</style>
</head>
<body>
<div id="app">
  <div id="left">
    <canvas id="graph" aria-label="Concept link graph"></canvas>
    <div id="bar"><h1 id="heading"></h1><input id="q" type="search" placeholder="Search concepts…" aria-label="Search concepts"><span class="muted" id="stats"></span></div>
    <div id="legend"></div>
  </div>
  <div id="right"><div id="detail"><p class="muted">Click a node or search to read a concept. Scroll to zoom, drag to pan.</p><ul id="results"></ul></div></div>
</div>
<script type="application/json" id="okf-data">__DATA__</script>
<script>
(function () {
  "use strict";
  var D = JSON.parse(document.getElementById("okf-data").textContent);
  var N = D.nodes, E = D.edges;
  function el(tag, text, cls) { var e = document.createElement(tag); if (text != null) e.textContent = String(text); if (cls) e.className = cls; return e; }
  document.getElementById("heading").textContent = D.title;
  document.getElementById("stats").textContent = D.concepts + " concepts \\u00b7 " + D.links + " links \\u00b7 " + D.content_hash.slice(0, 19) + "\\u2026";

  // colours by type (fixed order, so the same bundle always looks the same)
  var palette = ["#2f6fde", "#e0802b", "#2a9d63", "#c0392b", "#8e5bd0", "#b08900", "#d4508f", "#3a9fb0", "#7f8c8d", "#5d6d7e"];
  var typeCount = {}; N.forEach(function (n) { typeCount[n.type] = (typeCount[n.type] || 0) + 1; });
  var types = Object.keys(typeCount).sort(function (a, b) { return typeCount[b] - typeCount[a] || (a < b ? -1 : 1); });
  var colour = {}; types.forEach(function (t, i) { colour[t] = palette[i % palette.length]; });
  var legend = document.getElementById("legend");
  types.forEach(function (t) { var s = el("span"); var i = el("i"); i.style.background = colour[t]; s.appendChild(i); s.appendChild(document.createTextNode(t + " (" + typeCount[t] + ")")); legend.appendChild(s); });

  // deterministic layout: groups start on a circle, then a fixed number of force steps
  var seed = 7; function rnd() { seed = (seed * 16807) % 2147483647; return seed / 2147483647; }
  var groups = []; N.forEach(function (n) { if (groups.indexOf(n.group) < 0) groups.push(n.group); });
  N.forEach(function (n) {
    var g = groups.indexOf(n.group), a = 2 * Math.PI * g / Math.max(1, groups.length);
    n.x = Math.cos(a) * 300 + (rnd() - 0.5) * 200; n.y = Math.sin(a) * 300 + (rnd() - 0.5) * 200; n.vx = 0; n.vy = 0;
    n.r = 3 + Math.min(9, Math.sqrt(n.degree) * 1.6);
  });
  var adj = N.map(function () { return []; });
  E.forEach(function (e) { adj[e[0]].push(e[1]); adj[e[1]].push(e[0]); });
  var cell = 60;
  function step(alpha) {
    var grid = {};
    N.forEach(function (n, i) { var k = Math.floor(n.x / cell) + "," + Math.floor(n.y / cell); (grid[k] = grid[k] || []).push(i); });
    N.forEach(function (n, i) {
      var cx = Math.floor(n.x / cell), cy = Math.floor(n.y / cell);
      for (var dx = -2; dx <= 2; dx++) for (var dy = -2; dy <= 2; dy++) {
        var b = grid[(cx + dx) + "," + (cy + dy)]; if (!b) continue;
        for (var j = 0; j < b.length; j++) { var m = N[b[j]]; if (m === n) continue;
          var x = n.x - m.x, y = n.y - m.y, d2 = x * x + y * y + 0.01; if (d2 > 14400) continue;
          var f = 900 / d2 * alpha; n.vx += x * f; n.vy += y * f; }
      }
      n.vx -= n.x * 0.004 * alpha; n.vy -= n.y * 0.004 * alpha;
    });
    E.forEach(function (e) { var a = N[e[0]], b = N[e[1]]; var x = b.x - a.x, y = b.y - a.y, d = Math.sqrt(x * x + y * y) + 0.01;
      var f = (d - 40) * 0.02 * alpha / d; a.vx += x * f; a.vy += y * f; b.vx -= x * f; b.vy -= y * f; });
    N.forEach(function (n) { n.vx *= 0.6; n.vy *= 0.6; n.x += Math.max(-30, Math.min(30, n.vx)); n.y += Math.max(-30, Math.min(30, n.vy)); });
  }
  for (var t = 0; t < 260; t++) step(1 - t / 300);

  var cv = document.getElementById("graph"), ctx = cv.getContext("2d");
  var view = { x: 0, y: 0, k: 1 }, selected = -1, hits = null;
  function fit() {
    var minx = Infinity, miny = Infinity, maxx = -Infinity, maxy = -Infinity;
    N.forEach(function (n) { minx = Math.min(minx, n.x); miny = Math.min(miny, n.y); maxx = Math.max(maxx, n.x); maxy = Math.max(maxy, n.y); });
    var w = cv.clientWidth, h = cv.clientHeight;
    view.k = Math.min(w / (maxx - minx + 80), h / (maxy - miny + 80)) || 1;
    view.x = w / 2 - (minx + maxx) / 2 * view.k; view.y = h / 2 - (miny + maxy) / 2 * view.k;
  }
  function resize() { var dpr = window.devicePixelRatio || 1; cv.width = cv.clientWidth * dpr; cv.height = cv.clientHeight * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0); draw(); }
  function draw() {
    var w = cv.clientWidth, h = cv.clientHeight; ctx.clearRect(0, 0, w, h);
    ctx.save(); ctx.translate(view.x, view.y); ctx.scale(view.k, view.k);
    var dark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    ctx.lineWidth = 0.6 / view.k; ctx.strokeStyle = dark ? "rgba(200,200,210,0.18)" : "rgba(60,60,70,0.16)";
    ctx.beginPath(); E.forEach(function (e) { var a = N[e[0]], b = N[e[1]]; ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); }); ctx.stroke();
    if (selected >= 0) { ctx.strokeStyle = dark ? "#7aa5ff" : "#2f6fde"; ctx.lineWidth = 1.6 / view.k; ctx.beginPath();
      adj[selected].forEach(function (j) { ctx.moveTo(N[selected].x, N[selected].y); ctx.lineTo(N[j].x, N[j].y); }); ctx.stroke(); }
    N.forEach(function (n, i) {
      var dim = hits && !hits[i];
      ctx.globalAlpha = dim ? 0.15 : 1; ctx.fillStyle = colour[n.type];
      ctx.beginPath(); ctx.arc(n.x, n.y, n.r, 0, 2 * Math.PI); ctx.fill();
      if (n.stale || n.status === "deprecated") { ctx.strokeStyle = "#c0392b"; ctx.lineWidth = 1.5 / view.k; ctx.stroke(); }
      if (i === selected) { ctx.strokeStyle = dark ? "#fff" : "#000"; ctx.lineWidth = 2.5 / view.k; ctx.stroke(); }
    });
    ctx.globalAlpha = 1; ctx.fillStyle = dark ? "#e8e8ea" : "#1d1d1f"; ctx.font = (11 / view.k) + "px system-ui, sans-serif";
    N.forEach(function (n, i) { if (i === selected || (view.k > 1.6 && (!hits || hits[i])) || (hits && hits[i] && view.k > 0.6)) ctx.fillText(n.title, n.x + n.r + 2 / view.k, n.y + 3 / view.k); });
    ctx.restore();
  }
  function nodeAt(px, py) {
    var x = (px - view.x) / view.k, y = (py - view.y) / view.k, best = -1, bd = Infinity;
    N.forEach(function (n, i) { var d = (n.x - x) * (n.x - x) + (n.y - y) * (n.y - y); var r = n.r + 4 / view.k; if (d < r * r && d < bd) { bd = d; best = i; } });
    return best;
  }
  function show(i) {
    selected = i; var n = N[i], box = document.getElementById("detail"); box.replaceChildren();
    box.appendChild(el("div", n.id + " \\u00b7 " + n.type, "muted"));
    box.appendChild(el("h2", n.title));
    if (n.description) box.appendChild(el("p", n.description));
    var b = el("div", null, "badges");
    b.appendChild(el("span", n.trust)); b.appendChild(el("span", n.status));
    if (n.stale) b.appendChild(el("span", "STALE", "stale"));
    n.tags.forEach(function (t) { b.appendChild(el("span", "#" + t)); });
    box.appendChild(b);
    box.appendChild(el("p", "generated by " + (n.generated_by || "\\u2014") + (n.generated_at ? " at " + n.generated_at : ""), "muted"));
    if (n.resource) box.appendChild(el("p", "resource: " + n.resource, "muted"));
    if (adj[i].length) {
      box.appendChild(el("h3", "Linked concepts (" + adj[i].length + ")"));
      var ul = el("ul", null, "links");
      adj[i].slice().sort(function (a, c) { return N[a].title < N[c].title ? -1 : 1; }).forEach(function (j) {
        var li = el("li"), btn = el("button", N[j].title); btn.title = N[j].id; btn.onclick = function () { show(j); centre(j); }; li.appendChild(btn); ul.appendChild(li); });
      box.appendChild(ul);
    }
    box.appendChild(el("h3", "Body"));
    box.appendChild(el("pre", n.body));
    draw();
  }
  function centre(i) { view.x = cv.clientWidth / 2 - N[i].x * view.k; view.y = cv.clientHeight / 2 - N[i].y * view.k; draw(); }

  var drag = null;
  cv.addEventListener("mousedown", function (e) { drag = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y, moved: false }; cv.classList.add("dragging"); });
  window.addEventListener("mousemove", function (e) { if (!drag) return; var dx = e.clientX - drag.x, dy = e.clientY - drag.y; if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true; view.x = drag.vx + dx; view.y = drag.vy + dy; draw(); });
  window.addEventListener("mouseup", function (e) { if (!drag) return; var moved = drag.moved; drag = null; cv.classList.remove("dragging");
    if (!moved) { var r = cv.getBoundingClientRect(), i = nodeAt(e.clientX - r.left, e.clientY - r.top); if (i >= 0) show(i); } });
  cv.addEventListener("wheel", function (e) { e.preventDefault(); var r = cv.getBoundingClientRect(), px = e.clientX - r.left, py = e.clientY - r.top;
    var f = Math.exp(-e.deltaY * 0.0015), k = Math.max(0.05, Math.min(20, view.k * f)); view.x = px - (px - view.x) * k / view.k; view.y = py - (py - view.y) * k / view.k; view.k = k; draw(); }, { passive: false });
  document.getElementById("q").addEventListener("input", function (e) {
    var q = e.target.value.trim().toLowerCase(), res = document.getElementById("results");
    if (q.length < 2) { hits = null; draw(); if (res) res.replaceChildren(); return; }
    hits = N.map(function (n) { return (n.title + " " + n.id + " " + n.description + " " + n.tags.join(" ")).toLowerCase().indexOf(q) >= 0; });
    draw();
    if (!res || selected >= 0) return;
    res.replaceChildren();
    N.forEach(function (n, i) { if (hits[i] && res.children.length < 50) { var li = el("li"), btn = el("button", n.title); btn.onclick = function () { show(i); centre(i); }; li.appendChild(btn); res.appendChild(li); } });
  });
  window.addEventListener("resize", resize);
  fit(); resize();
})();
</script>
</body>
</html>
"""

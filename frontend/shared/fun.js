"use strict";
/* Fun mode: playful marks on a player (quiz) or team (arena). The host decides every time. A small stamp sits beside the name,
   a funny stand-in name replaces it on screens, and a "card" takes over the projector for a few seconds. Every card is a
   screen format the class already knows (wanted poster, TV breaking news, marksheet, FIR, WhatsApp forward...), drawn here
   in HTML and CSS, so no picture rights are involved. A host can add their own meme pictures under shared/fun/custom. */
const Fun = (() => {
  let STAMPS = null;     // loaded once from the server: the built-in marks plus any the host added
  const KEY = "cw-fun";
  const on = () => { try { return localStorage.getItem(KEY) === "1"; } catch { return false; } };
  const set = (v) => { try { localStorage.setItem(KEY, v ? "1" : "0"); } catch { /* ignore */ } };
  const e = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const kindOf = (k) => (/^[a-z0-9_-]+$/.test(k || "") ? k : "fir");
  const badge = (f) => (f && f.pill ? `<span class="fun-pill fp-${kindOf(f.stamp)}" title="${e(f.label)}">${e(f.pill)}</span>` : "");
  const closed = (g) => !!g && g.left === 0;     // 10 minutes after the game ended
  const toggle = (g) => closed(g) ? `<p class="muted small fun-note">Fun mode closed 10 minutes after the game ended.</p>` : `<div class="fun-bar"><label class="fun-toggle"><input type="checkbox" id="funOn" ${on() ? "checked" : ""}> Fun mode <span class="muted small">(roast odd names with stamps and cards)</span></label>${on() && g ? `<button type="button" class="btn ${g.on ? "" : "ghost"} small" id="funGal" data-on="${g.on ? 1 : 0}" ${g.on || g.count ? "" : "disabled"}>${g.on ? "Hide the gallery from the projector" : `Show the gallery on the projector (${g.count})`}</button>` : ""}${g && g.left != null ? `<span class="muted small fun-note">Closes in about ${Math.max(1, Math.ceil(g.left / 60))} min</span>` : ""}</div>`;
  /* Wire the gallery button: url is the session's gallery endpoint. */
  const wireGallery = (url, api, then) => {
    const b = document.getElementById("funGal"); if (!b) return;
    b.onclick = async () => { try { await api(url, { method: "POST", json: { on: b.dataset.on !== "1" } }); then && then(); } catch (er) { toast(er.message, true); } };
  };
  const chip = (p) => (on() && p.suggest ? `<span class="fun-hint small" title="This name looks unusual: a game character, a number or filler.">unusual name</span>` : "");

  /* One card, drawn from its kind. Plain HTML, sized in em so the menu can show the same card small. */
  const confetti = (n) => Array.from({ length: n }, (_, i) => `<i style="--x:${((i * 37) % 100)}%;--d:${(i % 7) * 0.35}s;--s:${6 + (i % 5) * 3}px;--h:${(i * 47) % 360}"></i>`).join("");
  const SIL = `<svg viewBox="0 0 100 120" aria-hidden="true"><rect width="100" height="120" fill="#c9c9c9"/><g stroke="#888" stroke-width="1"><path d="M0 20H100M0 40H100M0 60H100M0 80H100M0 100H100"/></g><circle cx="50" cy="48" r="22" fill="#555"/><path d="M8 120C8 84 30 74 50 74S92 84 92 120Z" fill="#555"/><rect x="26" y="40" width="48" height="10" rx="5" fill="#111"/></svg>`;
  const CUP = `<svg viewBox="0 0 64 64" aria-hidden="true"><path d="M18 8h28v14c0 10-6 17-14 17S18 32 18 22Z" fill="#f5c518" stroke="#8a6a00" stroke-width="3"/><path d="M18 12H8c0 12 5 18 12 19M46 12h10c0 12-5 18-12 19" fill="none" stroke="#8a6a00" stroke-width="3"/><rect x="28" y="39" width="8" height="10" fill="#d4a017"/><rect x="20" y="49" width="24" height="8" rx="2" fill="#8a6a00"/></svg>`;
  function cardHtml(c) {
    const n = e(c.name);
    if (c.img) return `<div class="fk fk-meme"><img src="${e(c.img)}" alt=""><p>${e(c.caption)}</p></div>`;
    switch (c.kind) {
      case "wanted": return `<div class="fk fk-wanted"><span class="fk-pin"></span><b class="fk-h">WANTED</b><div class="fk-sub">dead or alive (mostly asleep)</div><div class="fk-mug"><div class="fk-photo2">${SIL}<span class="fk-board">${n.length > 14 ? "420" : n} · 420</span></div></div><div class="fk-name">${n}</div><p>for crimes against naming</p><div class="fk-rew">Reward: 2 marks (deducted)</div><span class="fk-hole h1"></span><span class="fk-hole h2"></span></div>`;
      case "breaking": return `<div class="fk fk-breaking"><div class="fk-tag"><span><u></u>LIVE</span> BREAKING NEWS</div><div class="fk-head">${n} spotted on the leaderboard. Experts shocked.</div><div class="fk-lower"><b>Reporting live from the last bench</b><i>Sources: backbench · Mood: naraaz</i></div><div class="fk-ticker"><span>● Sir ne dekh liya ● Real naam kahan hai? ● Mummy ko bataya jayega ● Sources say: backbench ● Naam badalna zaroori hai ● Opposition demands a recount of marks ●</span></div></div>`;
      case "marksheet": return `<div class="fk fk-marks"><div class="fk-title">MARKSHEET · Class of Jugaad</div><div class="fk-line"><span>Name</span><b>${n}</b></div><div class="fk-line"><span>Creativity</span><b>100 / 100</b></div><div class="fk-line"><span>Seriousness</span><b class="fk-circ">0 / 100<svg viewBox="0 0 120 40" aria-hidden="true"><ellipse cx="60" cy="20" rx="56" ry="16" pathLength="1"/></svg></b></div><div class="fk-line"><span>Real naam</span><b class="fk-circ" style="--dl:.95s">0 / 100<svg viewBox="0 0 120 40" aria-hidden="true"><ellipse cx="60" cy="20" rx="56" ry="16" pathLength="1"/></svg></b></div><div class="fk-note">See me after class!!</div><div class="fk-result">RESULT: FAIL<small>grace marks refused</small></div></div>`;
      case "fir": return `<div class="fk fk-fir"><span class="fk-siren l"></span><span class="fk-siren r"></span><div class="fk-title">FIR No. 420 / 2026</div><div class="fk-line"><span>Accused</span><b>${n}</b></div><div class="fk-line"><span>Charge</span><b>Confusing sir with a fake naam</b></div><div class="fk-line"><span>Witnesses</span><b>The whole class</b></div><div class="fk-result">PAKDA GAYA</div><div class="fk-tape">CRIME SCENE · DO NOT CROSS · CRIME SCENE · DO NOT CROSS · CRIME SCENE</div></div>`;
      case "forward": return `<div class="fk fk-fwd"><div class="fk-fw">↪ Forwarded many times</div><div class="fk-typing"><i></i><i></i><i></i></div><div class="fk-bub"><p>🚨 <b>${n}</b> ne apna naam badal liya!!</p><p>Yeh message 10 logon ko bhejo, warna sir marks kaat denge 😤</p><span class="fk-time">10:42 <em>✓✓</em></span></div><div class="fk-cnt">Forwarded to <b>99+</b> groups</div></div>`;
      case "award": return `<div class="fk fk-award"><div class="fk-conf">${confetti(26)}</div><div class="fk-cup">${CUP}</div><div class="fk-title">CERTIFICATE OF EXCELLENCE</div><p>The <b>Sasta Naam Award</b> is proudly presented to</p><div class="fk-name"><span>${n}</span></div><p>for outstanding achievement in not using a real naam.</p><div class="fk-sign">Signed: Sir (naraaz)</div></div>`;
      case "mummy": return `<div class="fk fk-mummy"><div class="fk-waves"><i></i><i></i><i></i></div><div class="fk-ring">incoming call… 00:07</div><div class="fk-av">M</div><div class="fk-who">Mummy</div><p><b>${n}</b>?? Yeh kya naam hai beta? Real naam daalo abhi!</p><div class="fk-btns"><i>✕</i><i class="ok">✆</i></div></div>`;
      case "idcard": return `<div class="fk fk-id"><div class="fk-title">IDENTITY CARD</div><div class="fk-body"><div class="fk-photo"><span>?</span><u></u></div><div><div class="fk-line"><span>Name</span><b>${n}</b></div><div class="fk-line"><span>Real name</span><b>NOT FOUND</b></div><div class="fk-line"><span>Valid till</span><b>kabhi nahi</b></div></div></div><div class="fk-denied">ACCESS DENIED</div></div>`;
      case "keep": return `<div class="fk fk-ok"><div class="fk-conf">${confetti(14)}</div><div class="fk-stamp">THEEK HAI</div><div class="fk-name">${n}</div><p>is baar chalega. Next time real naam.</p></div>`;
      default: return `<div class="fk fk-fir"><div class="fk-title">${n}</div><p>${e(c.caption || "")}</p></div>`;
    }
  }

  /* The host's menu for one player or team. Every click posts to url; the preview shows what the class will see. */
  async function menu({ name, shown, fun, url, api, done }) {
    if (!STAMPS) { try { STAMPS = await api("/api/fun/stamps"); } catch (er) { toast(er.message, true); return; } }
    let cur = fun || null, sh = shown || name;
    const draw = () => {
      const st = cur && STAMPS.find((s) => s.id === cur.stamp);
      const prev = cur && cur.stamp === "keep" ? cardHtml({ kind: "keep", name: sh })
        : st ? cardHtml({ kind: st.id, name: sh, img: st.img, caption: (st.caption || "").replace("{name}", sh) }) : "";
      const box = modal(`<h2>Roast “${e(name)}” a little</h2>
        <p class="muted small">Only the projector and the phones change. The real name, the score and the answers stay as they are.${sh !== name ? ` Shown as <b>${e(sh)}</b>.` : ""}</p>
        <div class="fun-menu"><div class="fun-grid" role="group" aria-label="Marks">${STAMPS.map((s) => `<button type="button" class="fun-pick ${cur && cur.stamp === s.id ? "on" : ""}" data-stamp="${e(s.id)}" aria-pressed="${!!cur && cur.stamp === s.id}"><span class="fun-pill fp-${kindOf(s.id)}">${e(s.pill)}</span><span>${e(s.label)}</span></button>`).join("")}</div>
          <div class="fun-prev" aria-label="Preview of what the class will see">${prev || `<p class="muted small">Pick a mark to see what the class will see.</p>`}</div></div>
        <div class="actions fun-actions">
          <button type="button" class="btn small" data-act="card" ${prev ? "" : "disabled"}>Show it on the projector</button>
          <button type="button" class="btn ghost small" data-act="rename">Funny new name</button>
          <button type="button" class="btn ghost small" data-act="keep">Okay, fine</button>
          <button type="button" class="btn quiet small" data-act="clear">Clear</button>
          <button type="button" class="btn ghost small" data-close>Done</button></div>`);
      const send = async (body, msg) => {
        try { const r = await api(url, { method: "POST", json: body }); cur = r.fun; sh = r.shown || name; draw(); done && done(); if (msg) toast(msg); }
        catch (er) { toast(er.message, true); }
      };
      box.querySelectorAll("[data-stamp]").forEach((b) => (b.onclick = () => send({ stamp: cur && cur.stamp === b.dataset.stamp ? "" : b.dataset.stamp })));
      box.querySelectorAll("[data-act]").forEach((b) => (b.onclick = () => {
        const a = b.dataset.act;
        if (a === "card") send({ card: true }, "Sent to the projector.");
        else if (a === "rename") send({ rename: true });
        else if (a === "keep") send({ stamp: "keep", card: true }, "Sent to the projector.");
        else send({ clear: true });
      }));
    };
    draw();
  }

  /* The card on the projector: once per card, a few seconds, then gone. */
  let lastCard = null, timer = null;
  function showCard(c, calm) {
    if (!c || c.id === lastCard) return;
    lastCard = c.id;
    document.querySelectorAll(".fun-card").forEach((n) => n.remove());
    const el = document.createElement("div");
    el.className = "fun-card" + (calm ? " calm" : "");
    el.dataset.kind = /^[a-z0-9_-]+$/.test(c.kind || "") ? c.kind : "fir";
    el.setAttribute("role", "status");
    el.innerHTML = `<div class="fun-card-in">${cardHtml(c)}</div>`;
    document.body.appendChild(el);
    clearTimeout(timer);
    timer = setTimeout(() => { el.classList.add("out"); setTimeout(() => el.remove(), 400); }, 6000);
  }

  /* The gallery wall: everyone the host marked, together, until the host takes it down. items: [{name, kind, caption, img}]. */
  let galTimer = null;
  function showGallery(items, calm, left) {
    const old = document.querySelector(".fun-gal");
    clearTimeout(galTimer);
    if (items && items.length && left != null) galTimer = setTimeout(() => showGallery(null), left * 1000);   // after the game, the wall comes down by itself
    if (!items || !items.length) { if (old) old.remove(); document.body.classList.remove("fun-strip"); return; }
    const sig = JSON.stringify(items);
    if (old && old.dataset.sig === sig) return;
    if (old) old.remove();
    document.body.classList.toggle("fun-strip", left != null);
    if (left != null) {   // the game is over: a strip along the bottom, so the winner and the leaderboard stay on screen
      const strip = document.createElement("div");
      strip.className = "fun-gal strip" + (calm ? " calm" : "");
      strip.dataset.sig = sig;
      strip.setAttribute("role", "region");
      strip.setAttribute("aria-label", "Gallery of names the teacher marked");
      const chips = items.map((it) => `<span class="fun-chip">${badge({ stamp: it.kind, pill: it.pill, label: it.pill })}<b>${e(it.name)}</b></span>`).join("");
      strip.innerHTML = `<span class="fun-strip-h">Hall of Sasta Naam</span><div class="fun-strip-run"><div class="fun-strip-in">${chips}${items.length > 2 ? chips : ""}</div></div>`;
      document.body.appendChild(strip);
      return;
    }
    const n = items.length, cols = n <= 2 ? n : n <= 6 ? 3 : 4, rows = Math.ceil(n / cols);
    const el = document.createElement("div");
    el.className = "fun-gal" + (calm ? " calm" : "");
    el.dataset.sig = sig;
    el.setAttribute("role", "region");
    el.setAttribute("aria-label", "Gallery of names the teacher marked");
    el.style.setProperty("--cols", cols);
    el.style.setProperty("--fs", `min(${(84 / cols / 31).toFixed(3)}vw, ${(62 / rows / 15).toFixed(3)}vh)`);
    el.innerHTML = `<h2 class="fun-gal-h">Hall of Sasta Naam</h2><p class="fun-gal-s">Yeh sab real naam nahi hain. Attendance mein sahi naam hi chalega.</p>
      <div class="fun-gal-grid">${items.map((it, i) => `<div class="fun-tile" style="--r:${i % 2 ? 1.6 : -1.6}deg">${cardHtml(it)}</div>`).join("")}</div>`;
    document.body.appendChild(el);
  }

  /* Stamps beside the names in a plain list of <li> names (the lobby wall). marks: { shownName: publicMark }. */
  function markWall(ul, marks) {
    if (!ul) return;
    ul.querySelectorAll("li").forEach((li) => {
      li.querySelectorAll(".fun-pill").forEach((p) => p.remove());
      const m = marks && marks[li.firstChild ? li.firstChild.textContent : ""];
      if (m) li.insertAdjacentHTML("beforeend", badge(m));
    });
  }
  return { on, set, closed, badge, toggle, wireGallery, chip, menu, showCard, showGallery, markWall };
})();

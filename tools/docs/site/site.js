// Search, colours and keys. A page reads without it. MODES stands above: the modes' ids and names.
const root = document.documentElement, up = document.currentScript.dataset.up
const $ = (s, at = document) => at.querySelector(s), $$ = (s, at = document) => [...at.querySelectorAll(s)]
const load = file => new Promise(done => document.head.append(Object.assign(document.createElement("script"), { src: up + file, onload: done })))
const make = (tag, set, ...inside) => { const e = Object.assign(document.createElement(tag), set); e.append(...inside); return e }

// ── colours. A built-in mode is in site.css. Any other hue comes from hues.js, which is loaded when it's first asked for
const GLIDES = "rainbow", ROUND = 120000          // IRIDIUM: once round the hues in two minutes, as on the desktop
const names = Object.keys(MODES)
let clock, hue = saved.hue ?? 200

async function paint(h) {
  if (!window.HUES) await load("hues.js")
  hue = Math.round(h) % 360
  const values = HUES[root.dataset.tone][hue]
  root.style.cssText = HUES.names.map((n, i) => `--${n}:#${values.slice(i * 6, i * 6 + 6)}`).join(";")
}

async function show() {
  const mode = saved.mode || "orange"
  root.dataset.tone = saved.tone || (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark")
  root.dataset.mode = mode
  clearInterval(clock)
  if (mode == "custom") await paint(saved.hue ?? hue)
  else if (mode == GLIDES) {
    await paint(hue)
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches) clock = setInterval(() => document.hidden || paint(hue + 1), ROUND / 360)
  } else root.style.cssText = ""
  saved.style = root.style.cssText
  try { localStorage.digitalis = JSON.stringify(saved) } catch (e) { /* a browser that keeps nothing for files */ }
  $(".mode span").textContent = MODES[mode] || `HUE ${hue}`
  $("#dg-colours output").textContent = mode in MODES ? MODES[mode] : `${hue}°`
  $("#dg-colours input").value = hue
  for (const b of $$("[data-to]")) b.setAttribute("aria-pressed", b.dataset.to == mode)
  for (const b of $$("[data-tone]", $("#dg-tones"))) b.setAttribute("aria-pressed", b.dataset.tone == (saved.tone || ""))
}
const choose = mode => { saved.mode = mode; show() }

for (const id of names) {
  const to = () => { const b = make("button", { type: "button", onclick: () => choose(id) }); b.dataset.to = id; return b }
  const small = to(); small.textContent = MODES[id]; $("#dg-modes").append(small)
  if ($(".names")) { const big = to(); big.append(make("i"), MODES[id]); $(".names").append(big) }
}
$("#dg-colours").addEventListener("toggle", async e => {
  if (e.newState != "open" || root.style.getPropertyValue("--wheel")) return
  if (!window.HUES) await load("hues.js")
  const at = HUES.names.indexOf("primary") * 6
  $("#dg-colours").style.setProperty("--wheel", `linear-gradient(90deg,${HUES.dark.filter((_, h) => h % 12 == 0).map(v => "#" + v.slice(at, at + 6)).join()})`)
})
$("#dg-colours input").addEventListener("input", e => { saved.hue = +e.target.value; choose("custom") })
$("#dg-tones").addEventListener("click", e => { if ("tone" in e.target.dataset) { saved.tone = e.target.dataset.tone; show() } })
matchMedia("(prefers-color-scheme: light)").addEventListener("change", show)

// Firefox gives every file on disk a storage of its own, so there a link takes the colours along
if (location.protocol == "file:" && CSS.supports("-moz-appearance", "none")) addEventListener("click", e => {
  const a = e.target.closest("a[href]")
  if (a?.protocol == "file:" && a.pathname != location.pathname) a.search = `look=${saved.mode || "orange"},${hue},${saved.tone || ""}`
}, true)

// ── search
const box = $("#dg-search"), field = $("input", box), found = $("#dg-found")
let at = 0
const fold = s => s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "")
const safe = s => s.replace(/[&<>"]/g, c => `&#${c.charCodeAt(0)};`)

function score(e, words) {
  let sum = e.row ? 2 : e.anchor ? 3 : 12         // a page before its parts, a part before a row
  for (const w of words) {
    const i = e.name.indexOf(w)
    if (i == 0) sum += e.name.length == w.length ? 60 : 30
    else if (i > 0) sum += /[\w]/.test(e.name[i - 1]) ? 8 : 22
    else {
      const j = e.text.search(new RegExp(`(^|[^a-z0-9])${w.replace(/[^\w]/g, "\\$&")}`))
      if (j >= 0) sum += 9 - Math.min(5, j / 60)
      else if (e.page.includes(w)) sum += 5
      else if (e.text.includes(w)) sum += 2
      else return 0
    }
  }
  return sum - Math.min(4, e.name.length / 30)
}

const lit = (s, words) => words.length ? safe(s).replace(new RegExp(words.map(w => safe(w).replace(/[^\w&#;]/g, "\\$&")).join("|"), "gi"), "<mark>$&</mark>") : safe(s)
function around(text, words) {                     // the text from a little before the first word that's in it
  const i = Math.min(...words.map(w => fold(text).indexOf(w)).filter(i => i >= 0))
  return i > 70 && i < Infinity ? "… " + text.slice(text.indexOf(" ", i - 40) + 1, i + 160) : text.slice(0, 200)
}

function search() {
  const words = fold(field.value).split(/[\s+]+/).filter(Boolean), [pages, entries] = INDEX
  search.all ??= entries.map(([p, anchor, name, text, row]) => ({ p, anchor, row, name: fold(name), text: fold(text), page: fold(pages[p][0]), shown: name, said: text }))
  const best = words.length ? search.all.map(e => [score(e, words), e]).filter(x => x[0]).sort((a, b) => b[0] - a[0])
    : search.all.filter(e => !e.anchor).map(e => [1, e])
  const one = new Set(), list = best.filter(([, e]) => { const k = e.p + e.shown; return !one.has(k) && one.add(k) }).slice(0, 40)
  $("output", box).textContent = words.length ? `${best.length} FOUND` : `${pages.length} PAGES`
  found.innerHTML = list.map(([, e], i) => `<a role="option" id="f${i}" tabindex="-1" href="${up}${pages[e.p][1]}${e.anchor && "#" + e.anchor}">`
    + `<span>${lit(e.shown || pages[e.p][0], words)}</span><small>${e.anchor ? safe(pages[e.p][0]) : ""}</small>${e.said ? `<p>${lit(around(e.said, words), words)}</p>` : ""}</a>`).join("")
    || `<p class="none">Nothing has all of these words. Fewer of them find more.</p>`
  move(0, 0)
}
function move(by, to) {
  const all = $$("a", found)
  if (!all.length) return
  all[at]?.classList.remove("on")
  at = to ?? (at + by + all.length) % all.length
  all[at].classList.add("on")
  field.setAttribute("aria-activedescendant", all[at].id)
  to === 0 ? found.scrollTo(0, 0) : all[at].scrollIntoView({ block: "nearest" })
}
async function ask(words) {
  if (!box.open) box.showModal()
  if (words !== undefined) field.value = words
  field.select()
  if (!window.INDEX) await load("index.js")
  search()
}
for (const b of $$(".find")) b.onclick = () => ask()
field.addEventListener("input", () => window.INDEX && search())
found.addEventListener("pointermove", e => { const a = e.target.closest("a"); if (a && !a.classList.contains("on")) { $(".on", found)?.classList.remove("on"); at = +a.id.slice(1); a.classList.add("on") } })
box.addEventListener("click", e => { if (e.target == box || e.target.closest("a")) box.close() })
field.addEventListener("keydown", e => {
  const step = { ArrowDown: 1, ArrowUp: -1, PageDown: 8, PageUp: -8 }[e.key]
  if (step) { e.preventDefault(); move(step) }
  if (e.key == "Enter") $(".on", found)?.click()
})

// ── keys
addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key == "k") { e.preventDefault(); return ask() }
  if (e.ctrlKey || e.metaKey || e.altKey || box.open || e.target.matches("input")) return
  const go = { "[": "prev", "]": "next" }[e.key]
  if (e.key == "/") { e.preventDefault(); ask() }
  else if (go) $(`.turn [rel=${go}]`)?.click()
  else if (e.key.toLowerCase() == "m") choose(names[(names.indexOf(saved.mode || "orange") + 1) % names.length])
})

// ── the text: a link on each heading, a button on each block of code, where the reader is
for (const h of $$("main :is(h2, h3, h4)[id]")) h.append(make("a", { className: "to", href: "#" + h.id, textContent: "#", ariaLabel: "Link to this part" }))
for (const pre of $$("body:not(.source) main pre")) {
  const b = make("button", { type: "button", className: "copy", textContent: "COPY" })
  b.onclick = async () => { await navigator.clipboard.writeText($("code", pre).textContent.trimEnd()); b.textContent = "COPIED"; setTimeout(() => b.textContent = "COPY", 1200) }
  pre.append(b)
}
const marks = $$("aside a").map(a => [a, document.getElementById(decodeURIComponent(a.hash.slice(1)))]).filter(m => m[1])
if (marks.length) {
  let waits = false
  const spy = () => {
    waits = false
    const end = innerHeight + scrollY >= root.scrollHeight - 4
    const here = end ? marks.at(-1) : marks.findLast(m => m[1].getBoundingClientRect().top < 140) || marks[0]
    for (const m of marks) m[0].classList.toggle("here", m == here)
  }
  addEventListener("scroll", () => waits || (waits = requestAnimationFrame(spy)), { passive: true })
  spy()
}
// a box of a drawing under the pointer shows what it's joined to
for (const g of $$(".graph")) {
  const on = n => { for (const l of $$(".line", g)) { const of = l.dataset.of.split(" "); if (of.includes(n)) { l.classList.add("on"); for (const o of of) $(`[data-n="${o}"]`, g).classList.add("on") } } }
  for (const b of $$(".box", g)) { b.onpointerenter = () => on(b.dataset.n); b.onpointerleave = () => $$(".on", g).forEach(e => e.classList.remove("on")) }
}
// a link to a row in a closed part opens it
const reveal = () => { const e = document.getElementById(decodeURIComponent(location.hash.slice(1))), part = e?.closest("details:not([open])"); if (part) { part.open = true; e.scrollIntoView() } }
addEventListener("hashchange", reveal)
reveal()
const here = $("nav [aria-current]")
if (here) $("nav").scrollTop = here.offsetTop - innerHeight / 2
show()
const words = new URLSearchParams(location.search).get("q")
if (words) ask(words)

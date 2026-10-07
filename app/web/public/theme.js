// Applied before the first paint. React sets this too, but it mounts a frame later,
// and a white flash on every reload of a dark app is a real annoyance.
// "system" is stored as no attribute at all, so the CSS media query decides.
//
// A file of its own rather than inline in index.html: the server's content-security policy
// is `script-src 'self'`, which refuses inline script. It refused this one on every load from
// §226 until it moved here (bugs.md §4). Loaded by a plain <script src> in <head>, so it still
// runs before anything is drawn.
try {
  var stored = localStorage.getItem("tgsell.theme");
  if (stored === "light" || stored === "dark")
    document.documentElement.setAttribute("data-theme", stored);
} catch (e) {}

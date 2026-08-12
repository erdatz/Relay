/* ============================================================
   Relay - playlist-list.js
   Render de ítems de playlist (módulo DOM): la estrella SVG y el
   armado del <li> vivían duplicados en tres loaders; acá viven
   una sola vez. Cada loader le pasa el ítem, el label, si va con
   estrella y la selección inicial; el toggle avisa por callback.
   ============================================================ */

"use strict";

const PlaylistList = (function () {
  const STAR_PATH =
    '<path d="M6 1l1.5 3.1 3.4.4-2.5 2.3.7 3.3L6 8.6 2.9 10.1l.7-3.3L1.1 4.5l3.4-.4z" fill="currentColor"/>';

  /* Crea el <li> de una playlist con checkbox, label, count y la
     estrella de favoritos si aplica. Devuelve { li, cb } para que
     el caller administre el Set de selección. */
  function createPlaylistItem(p, { label, checked, showStar, onToggle }) {
    const li = document.createElement("li");
    li.className = "playlist-item" + (showStar ? " is-favorite" : "");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.id = "pl-" + p.id;
    cb.checked = checked;

    const nameLabel = document.createElement("label");
    nameLabel.htmlFor = cb.id;
    nameLabel.className = "playlist-item__name";
    nameLabel.textContent = label;

    if (showStar) {
      const star = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      star.setAttribute("width", "12");
      star.setAttribute("height", "12");
      star.setAttribute("viewBox", "0 0 12 12");
      star.setAttribute("aria-hidden", "true");
      star.setAttribute("class", "playlist-item__star");
      star.innerHTML = STAR_PATH;
      nameLabel.prepend(star);
    }

    const count = document.createElement("span");
    count.className = "playlist-item__count";
    count.textContent = `${p.count} canciones`;

    li.append(cb, nameLabel, count);
    li.addEventListener("click", (e) => {
      if (e.target === cb) return;
      cb.checked = !cb.checked;
      onToggle(cb);
    });
    cb.addEventListener("change", () => onToggle(cb));
    return { li, cb };
  }

  return { createPlaylistItem };
})();

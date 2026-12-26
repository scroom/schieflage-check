// Ermittelt im Browser, welche Videos und Shorts auf der Trefferseite
// tatsächlich sichtbar sind.
//
// Rückgabe: { tiles: [[videoId, sichtbar, bereich], ...], shelves: [titel, ...] }
//  - tiles: eine Zeile je Kachel in Seitenreihenfolge. bereich = -1 für die
//    normale Trefferliste, sonst die laufende Nummer des Bereichs (Top-News,
//    Shorts-Raster, "Neueste Videos von ..."), gezählt in Seitenreihenfolge
//    über alle Bereiche, die mindestens eine Kachel enthalten.
//  - shelves: Überschriften dieser Bereiche (nur zur Kontrolle).
// Dasselbe Video kann mehrfach vorkommen; jede Stelle wird einzeln bewertet.
//
// Unsichtbar ist eine Kachel, wenn sie
//  - ausgeblendet ist (display:none, hidden, visibility:hidden), z. B. hinter
//    "Mehr anzeigen",
//  - in einem Karussell (z. B. "Top-News") außerhalb des sichtbaren
//    Ausschnitts liegt, also erst nach Klick auf den Pfeil erscheint.
// Gar nicht gerenderte Einträge fehlen in der Liste und gelten als unsichtbar.
// Ob eine Kachel erst nach Scrollen im Bildschirm erscheint, spielt keine Rolle.
() => {
  const TILE = [
    "ytd-video-renderer",
    "ytd-grid-video-renderer",
    "ytd-reel-item-renderer",
    "ytm-shorts-lockup-view-model",
    "ytm-shorts-lockup-view-model-v2",
    "yt-lockup-view-model",
    "ytd-rich-item-renderer",
  ].join(",");
  // Werbung und Community-Beiträge stehen nicht in der ausgewerteten Liste.
  const ADS = [
    "ytd-backstage-post-thread-renderer",
    "ytd-backstage-post-renderer",
    "ytd-post-renderer",
    "ytd-ad-slot-renderer",
    "ytd-in-feed-ad-layout-renderer",
    "ytd-promoted-sparkles-web-renderer",
    "ytd-promoted-video-renderer",
    "ytd-search-pyv-renderer",
  ].join(",");

  const idOf = (href) => {
    const match = href.match(/[?&]v=([\w-]+)/) || href.match(/\/shorts\/([\w-]+)/);
    return match ? match[1] : null;
  };

  const isShown = (element) => {
    if (element.checkVisibility &&
        !element.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) {
      return false;
    }
    const rect = element.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) {
      return false;
    }
    // Horizontal abgeschnitten durch einen Vorfahren mit overflow != visible?
    let left = rect.left;
    let right = rect.right;
    let parent = element.parentElement;
    while (parent && parent !== document.body) {
      const style = getComputedStyle(parent);
      if (style.overflowX !== "visible") {
        const box = parent.getBoundingClientRect();
        left = Math.max(left, box.left);
        right = Math.min(right, box.right);
      }
      parent = parent.parentElement;
    }
    return right - left >= rect.width * 0.5 && right > 0 && left < window.innerWidth;
  };

  // Oberster Block innerhalb der Trefferliste, zu dem ein Element gehört.
  // Ist der Block die Kachel selbst, gehört sie zur normalen Liste; sonst
  // steckt sie in einem Bereich (Regal, Raster, Karussell).
  const blockOf = (element) => {
    const section = element.closest("ytd-item-section-renderer");
    const contents = section ? section.querySelector(":scope > #contents") : null;
    if (!contents) {
      return null;
    }
    let node = element;
    while (node && node.parentElement !== contents) {
      node = node.parentElement;
    }
    return node;
  };

  const titleOf = (block) => {
    const heading = block.querySelector("#title, h2, [role='heading']");
    return heading ? heading.textContent.trim().replace(/\s+/g, " ").slice(0, 80) : "";
  };

  const root = document.querySelector("ytd-search") || document;
  // Links zu Videos/Shorts und Kanal-Kacheln, in Dokumentreihenfolge.
  const links = root.querySelectorAll(
    'a[href*="/watch?v="], a[href*="/shorts/"], ytd-channel-renderer');
  const tiles = [];
  const shelves = [];
  const tileIndex = new Map();   // Kachel-Element -> Index in tiles
  const shelfIndex = new Map();  // Block-Element -> laufende Bereichsnummer
  let previous = null;           // für Links ohne erkennbare Kachel

  for (const link of links) {
    if (link.closest(ADS)) {
      continue;
    }
    if (link.matches("ytd-channel-renderer")) {
      tiles.push(["#channel", isShown(link), -1]);
      previous = null;
      continue;
    }
    const id = idOf(link.getAttribute("href") || "");
    if (!id) {
      continue;
    }
    const shown = isShown(link);
    const tile = link.closest(TILE);
    const owner = tile || link;

    if (tile && tileIndex.has(tile)) {
      const row = tiles[tileIndex.get(tile)];
      row[1] = row[1] || shown;
      continue;
    }
    if (!tile && previous && previous[0] === id) {
      previous[1] = previous[1] || shown;
      continue;
    }

    const block = blockOf(owner);
    let shelf = -1;
    if (block && block !== owner && !block.matches(TILE)) {
      if (!shelfIndex.has(block)) {
        shelfIndex.set(block, shelves.length);
        shelves.push(titleOf(block));
      }
      shelf = shelfIndex.get(block);
    }
    const row = [id, shown, shelf];
    tiles.push(row);
    if (tile) {
      tileIndex.set(tile, tiles.length - 1);
      previous = null;
    } else {
      previous = row;
    }
  }
  return { tiles, shelves };
}

// Finds out in the browser which videos and Shorts are really visible on the
// result page.
//
// Returns { tiles: [[videoId, visible, shelf], ...], shelves: [heading, ...] }
//  - tiles: one row per tile in page order. shelf = -1 for the main result list,
//    otherwise the running number of the shelf (Top news, Shorts, "Latest from
//    ..."), counting only shelves with at least one tile.
//  - shelves: headings of these shelves, for checking by eye only.
// The same video can appear several times; every place is judged on its own.
//
// A tile is hidden if it
//  - is switched off (display:none, hidden, visibility:hidden), for example
//    behind "Show more",
//  - lies outside the visible part of a carousel (for example "Top news") and
//    only appears after clicking the arrow.
// Entries that were not rendered at all are missing here and count as hidden.
// Whether one has to scroll down to see a tile does not matter.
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
  // Advertising and community posts are not part of the evaluated list.
  const NOT_RESULTS = [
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
    // Cut off horizontally by an ancestor with overflow other than visible?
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

  // Topmost block of the result list an element belongs to. If that block is
  // the tile itself, it is part of the main list; otherwise it sits in a shelf.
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
  // Links to videos and Shorts plus channel cards, in document order.
  const links = root.querySelectorAll(
    'a[href*="/watch?v="], a[href*="/shorts/"], ytd-channel-renderer');
  const tiles = [];
  const shelves = [];
  const tileIndex = new Map();   // tile element -> index in tiles
  const shelfIndex = new Map();  // block element -> number of the shelf
  let previous = null;           // for links without a recognisable tile

  for (const link of links) {
    if (link.closest(NOT_RESULTS)) {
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

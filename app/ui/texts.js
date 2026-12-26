// Fills the page with texts in the language the app has chosen.
let texts = {};

function format(text, values = {}) {
  return text.replace(/\{(\w+)\}/g, (_match, name) => values[name] ?? '');
}

const text = (key, values) => format(texts[key], values);

async function loadTexts() {
  texts = await app.texts();
  document.documentElement.lang = texts.language;
  for (const element of document.querySelectorAll('[data-text]')) element.textContent = text(element.dataset.text);
  document.getElementById('frame').alt = text('frame_description');
  document.getElementById('compare').title = text('compare_details');
}

const timeText = (time) => new Date(time).toLocaleString(texts.language, {
  weekday: 'short', day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit',
});

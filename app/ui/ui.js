const $ = (id) => document.getElementById(id);
let stand = null;
let bildAdresse = null;

const uhr = (zeit) => new Date(zeit).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
const tagUhr = (zeit) => new Date(zeit).toLocaleString('de-DE', { weekday: 'short', day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' });

const STATUS = {
  ok: (s) => `${s.sichtbar} Treffer`,
  few_results: (s) => `nur ${s.sichtbar} Treffer`,
  captcha: () => 'Sicherheitsabfrage',
  consent_failed: () => 'Cookie-Hinweis blieb stehen',
  consent_reappeared: () => 'Cookie-Hinweis kam wieder',
  error: () => 'nicht geladen',
};

function zeile() {
  if (stand.laeuft) {
    const nummer = Math.min(stand.nummer + 1, stand.anzahl || 1);
    if (stand.phase === 'pause') return `Kurze Pause vor „${stand.begriff}“ (${nummer} von ${stand.anzahl})`;
    return stand.begriff ? `Sucht „${stand.begriff}“ (${nummer} von ${stand.anzahl})` : 'Messung beginnt …';
  }
  if (stand.gesperrtBis && new Date(stand.gesperrtBis) > new Date()) return `Pause bis ${tagUhr(stand.gesperrtBis)} Uhr`;
  if (stand.automatik && stand.termin) return `Nächste Messung: ${tagUhr(stand.termin)} Uhr`;
  if (stand.letzterLauf) {
    const l = stand.letzterLauf;
    return `Letzte Messung: ${tagUhr(l.beendet)} Uhr, ${l.ok} von ${l.gesamt} Suchen gelungen${l.ergebnis === 'vollständig' ? '' : ` (${l.ergebnis})`}`;
  }
  return 'Noch keine Messung';
}

function leerText() {
  if (stand.laeuft && !stand.zuschauen) return ['Läuft im Hintergrund', 'Schalte „Zuschauen“ ein, um die aufgerufenen Seiten zu sehen.'];
  if (stand.laeuft) return ['Gleich geht es los', 'Hier erscheint die nächste Trefferseite.'];
  return ['Gerade läuft keine Messung', 'Du kannst das Fenster schließen. Die App bleibt im Hintergrund, bis du sie beendest.'];
}

function liste() {
  $('begriffe').replaceChildren(...stand.begriffe.map((begriff) => {
    const eintrag = document.createElement('li');
    const name = document.createElement('b');
    const wert = document.createElement('span');
    name.textContent = begriff;
    const suchen = stand.suchen.filter((s) => s.begriff === begriff);
    if (suchen.length) {
      wert.textContent = suchen.length > 1
        ? (suchen.every((s) => s.status === 'ok') ? 'dreifach gemessen' : suchen.map((s) => (STATUS[s.status] || STATUS.error)(s)).join(', '))
        : (STATUS[suchen[0].status] || STATUS.error)(suchen[0]);
      wert.title = suchen.map((s) => s.fehler).filter(Boolean).join('\n');
      eintrag.classList.toggle('schlecht', suchen.some((s) => s.status !== 'ok'));
    } else if (stand.laeuft && stand.phase === 'suche' && stand.begriff === begriff) {
      eintrag.className = 'jetzt';
      wert.textContent = 'wird gesucht';
    }
    eintrag.append(name, wert);
    return eintrag;
  }));
}

function teilnahme(v) {
  if (!v.station) return ['Gespeichert wird nur auf diesem Rechner.', v.fehler].filter(Boolean).join(' ');
  const teile = [v.senden ? `Überträgt an ${v.name} als ${v.station}, bisher ${v.gesendet} Suchen.` : 'Die Übertragung ist angehalten.'];
  if (v.wartend) teile.push(`${v.wartend} warten noch.`);
  if (v.senden && v.fehler) teile.push(v.fehler);
  return teile.join(' ');
}

function bildWeg() {
  $('bild').hidden = true;
  $('leer').hidden = false;
  if (bildAdresse) URL.revokeObjectURL(bildAdresse);
  bildAdresse = null;
}

function neuer(a, b) {
  const [x, y] = [a, b].map((v) => v.split('.').map(Number));
  return (x[0] - y[0] || x[1] - y[1] || x[2] - y[2]) > 0;
}

function zeigen(aktuell) {
  stand = aktuell;
  document.body.classList.toggle('misst', stand.laeuft);
  $('zeile').textContent = zeile() + (stand.test ? ' · Testseite' : '');
  $('haupt').textContent = stand.laeuft ? 'Abbrechen' : 'Jetzt messen';
  $('meldung').hidden = !stand.meldung;
  $('meldung').textContent = stand.meldung || '';
  $('teilnahme').textContent = teilnahme(stand.verbindung);
  $('abmelden').hidden = !stand.verbindung.station;
  $('mitmachen').textContent = !stand.verbindung.station ? 'Ergebnisse übertragen …'
    : stand.verbindung.senden ? 'Übertragung anhalten' : 'Übertragung fortsetzen';
  const neueste = stand.verbindung.neuesteApp;
  if (neueste && neuer(neueste, stand.version) && !stand.meldung) {
    $('meldung').hidden = false;
    $('meldung').textContent = `Version ${neueste} ist verfügbar. Du benutzt ${stand.version}.`;
  }
  $('automatik').checked = stand.automatik;
  $('zuschauen').checked = stand.zuschauen;
  $('ordner').textContent = stand.ordner;
  $('version').textContent = `Version ${stand.version}`;
  $('ordner-waehlen').disabled = $('vergleichen').disabled = stand.laeuft;
  [$('leer-titel').textContent, $('leer-text').textContent] = leerText();
  if (!stand.laeuft || !stand.zuschauen) bildWeg();
  liste();
}

// Vor der ersten Messung einmal erklären, worauf man sich einlässt
let nachHinweis = null;
function erstHinweis(weiter) {
  if (stand.hinweisGelesen) return weiter();
  nachHinweis = weiter;
  $('hinweis').showModal();
}
$('hinweis-ok').onclick = () => {
  $('hinweis').close();
  app.tun('hinweis-gelesen');
  nachHinweis();
};
$('hinweis-nein').onclick = () => $('hinweis').close();

$('haupt').onclick = () => (stand.laeuft ? app.tun('abbrechen') : erstHinweis(() => app.tun('messen')));
$('automatik').onchange = (e) => {
  if (!e.target.checked) return app.tun('automatik', false);
  e.target.checked = false;  // erst nach dem Hinweis wirklich einschalten
  erstHinweis(() => app.tun('automatik', true));
};
$('zuschauen').onchange = (e) => app.tun('zuschauen', e.target.checked);
for (const id of ['ordner-zeigen', 'ordner-waehlen', 'beenden', 'abmelden']) $(id).onclick = () => app.tun(id);
$('vergleichen').onclick = () => erstHinweis(() => app.tun('vergleichen'));

const LAENDER = ['Baden-Württemberg', 'Bayern', 'Berlin', 'Brandenburg', 'Bremen', 'Hamburg', 'Hessen',
  'Mecklenburg-Vorpommern', 'Niedersachsen', 'Nordrhein-Westfalen', 'Rheinland-Pfalz', 'Saarland',
  'Sachsen', 'Sachsen-Anhalt', 'Schleswig-Holstein', 'Thüringen'];
$('region').append(...LAENDER.map((land) => new Option(land)));
$('mitmachen').onclick = () => {
  if (stand.verbindung.station) app.tun('senden', !stand.verbindung.senden);
  else $('dialog').showModal();
};
$('schliessen').onclick = () => $('dialog').close();
$('anmeldung').onsubmit = async (e) => {
  e.preventDefault();
  const knopf = e.submitter;
  knopf.disabled = true;
  const fehler = await app.tun('anmelden', { einladung: $('code').value, region: $('region').value });
  knopf.disabled = false;
  $('anmeldefehler').hidden = !fehler;
  $('anmeldefehler').textContent = fehler || '';
  if (!fehler) $('dialog').close();
};

app.beiStand(zeigen);
app.beiBild((daten) => {
  if (!stand || !stand.laeuft || !stand.zuschauen) return;
  const alt = bildAdresse;
  bildAdresse = URL.createObjectURL(new Blob([daten], { type: 'image/jpeg' }));
  $('bild').src = bildAdresse;
  $('bild').hidden = false;
  $('leer').hidden = true;
  if (alt) setTimeout(() => URL.revokeObjectURL(alt), 1000);
});
app.stand().then(zeigen);

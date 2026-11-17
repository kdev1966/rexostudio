/* ==================================================================== */
/* Parcours guide d'un evenement : un ecran a la fois.                   */
/*   0 Importer  1 Trier  2 Moments forts  3 Photos  4 Generique  5 FilmCraft */
/* L'etape vient du serveur (montagia/parcours.py, detail.parcours) ; le */
/* travail sans decision s'enchaine seul, il s'arrete pour les choix.    */
/* Le mode expert (onglets Video, Photo, Montage) reste disponible.      */
/* ==================================================================== */

const GD = { running: false, run: null, review: -1, keep: null, keepFor: '', auto: {}, error: null, view: '' };
const GD_STEPS = ['Importer', 'Trier', 'Moments forts', 'Photos', 'Générique & teaser', 'FilmCraft'];
const GD_RENDER_KEYS = { 'Générique': 'generique', 'Teaser': 'teaser', 'Clip 3D': 'clip' };

/* -- mode expert : choix garde sur ce navigateur ------------------------ */
function expertMode() {
  try { return localStorage.getItem('rexo-expert') === '1'; } catch (e) { return false; }
}

function setExpert(on) {
  try { localStorage.setItem('rexo-expert', on ? '1' : '0'); } catch (e) { /* facultatif */ }
  applyMode();
  if (on) showPart(EVD.part || 'video');
  else renderGuide();
}

function applyMode() {
  const on = expertMode();
  $('#view-event').classList.toggle('guided', !on);
  $('#btn-expert').setAttribute('aria-pressed', on ? 'true' : 'false');
  $('#btn-expert').textContent = 'Mode expert : ' + (on ? 'oui' : 'non');
}

$('#btn-expert').addEventListener('click', () => setExpert(!expertMode()));

/* -- notes : une a la fois, et le journal de l'evenement ---------------- */
function journalKey() { return 'rexo-journal-' + EVD.id; }

function journal() {
  try { return JSON.parse(localStorage.getItem(journalKey()) || '[]'); } catch (e) { return []; }
}

function note(kind, text) {
  const d = new Date();
  const entry = { kind: kind, text: text, time: String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0') };
  const list = [entry].concat(journal()).slice(0, 200);
  try { localStorage.setItem(journalKey(), JSON.stringify(list)); } catch (e) { /* facultatif */ }
  showMemo(entry);
  renderJournal();
}

const MEMO_MARK = { ok: '✓', warn: '!', err: '✕', info: 'i' };

function showMemo(entry) {
  const memo = $('#gd-memo');
  if (!entry) { memo.classList.add('hidden'); return; }
  memo.classList.remove('hidden');
  memo.className = 'gd-memo k-' + entry.kind;
  $('#gd-memo-mark').textContent = MEMO_MARK[entry.kind] || 'i';
  $('#gd-memo-text').textContent = entry.text;
  $('#gd-journal-count').textContent = journal().length;
}

function renderJournal() {
  $('#gd-journal-list').innerHTML = journal().map((j) =>
    '<li class="k-' + escapeHtml(j.kind) + '"><span class="t">' + escapeHtml(j.time) + '</span><span>' +
    escapeHtml(j.text) + '</span></li>').join('') || '<li class="muted">Rien pour l’instant.</li>';
  $('#gd-journal-count').textContent = journal().length;
}

$('#gd-journal-btn').addEventListener('click', () => {
  const box = $('#gd-journal');
  const open = box.classList.toggle('hidden') === false;
  $('#gd-journal-btn').setAttribute('aria-expanded', open ? 'true' : 'false');
  if (open) renderJournal();
});
$('#gd-journal-close').addEventListener('click', () => {
  $('#gd-journal').classList.add('hidden');
  $('#gd-journal-btn').setAttribute('aria-expanded', 'false');
});

/* -- travail de fond : promesse suivie par le flux du serveur ------------ */
function guideJob(url, body, run) {
  return new Promise((resolve, reject) => {
    if (S.busy) { reject(new Error('Un traitement est déjà en cours')); return; }
    S.busy = true;
    GD.running = true;
    GD.error = null;
    GD.run = Object.assign({ progress: 0, step: 'Démarrage' }, run);
    renderGuide();
    const end = () => { S.busy = false; GD.running = false; GD.run = null; };
    post(url, Object.assign({ id: EVD.id }, body || {})).then((data) => {
      follow(data.job_id, resolve, reject, end);
    }).catch((err) => { end(); reject(err); });
  });
}

function follow(jobId, resolve, reject, end) {
  const es = new EventSource('/api/jobs/' + jobId + '/events');
  es.onmessage = (m) => {
    let e;
    try { e = JSON.parse(m.data); } catch (err) { return; }
    if (e.type === 'snapshot' && e.job) setRun(e.job.progress, e.job.step);
    else if (e.type === 'progress') setRun(e.progress, e.step);
    else if (e.type === 'done') { es.close(); end(); resolve(e.result || {}); }
    else if (e.type === 'error') { es.close(); end(); reject(new Error(e.error || 'Échec')); }
  };
  es.onerror = () => { es.close(); end(); reject(new Error('Liaison avec Rexo perdue')); };
}

function setRun(progress, step) {
  if (!GD.run) return;
  GD.run.progress = progress || 0;
  if (step) GD.run.step = step;
  const pct = Math.round(GD.run.progress * 100);
  const fill = $('#gd-run-fill');
  if (fill) {
    fill.style.width = pct + '%';
    $('#gd-run-pct').textContent = pct + ' % · ' + GD.run.step;
    $('#gd-run-bar').setAttribute('aria-valuenow', String(pct));
  }
}

// Un traitement de cet evenement deja en route (page rechargee, retour d'un autre ecran) : on le suit
async function reattach() {
  if (GD.running || S.busy) return;
  try {
    const data = await api('/api/jobs');
    const job = (data.jobs || []).find((j) => (j.status === 'running' || j.status === 'queued') &&
      (j.title || '').endsWith(': ' + EVD.id.split('/').pop()));
    if (!job) return;
    S.busy = true;
    GD.running = true;
    GD.run = { title: job.title.split(' : ')[0], detail: 'Traitement en cours, lancé plus tôt.', progress: job.progress, step: job.step };
    renderGuide();
    follow(job.id, () => { note('ok', GD_LAST_DONE + ' : terminé'); loadDerush(); },
      (err) => { note('err', err.message); loadDerush(); },
      () => { S.busy = false; GD.running = false; GD.run = null; });
  } catch (e) { /* rien a suivre */ }
}
let GD_LAST_DONE = 'Traitement';

/* -- enchainements ---------------------------------------------------------- */
async function runStep(fn) {
  try { await fn(); } catch (err) {
    GD.error = err.message;
    note('err', err.message);
  }
  await loadDerush();
}

function plural2(n, one, many) { return n + ' ' + (n > 1 ? many : one); }

async function doImport(source) {
  const r = await guideJob('/api/events/import', { source: source },
    { title: 'Copie et vérification', detail: 'Chaque fichier est copié puis relu et comparé à l’original. La carte n’est jamais modifiée.' });
  const a = r.analysis || {};
  note(r.copied ? 'ok' : 'info', r.copied
    ? plural2(r.copied, 'fichier copié', 'fichiers copiés') + ' et vérifié' + (r.copied > 1 ? 's' : '') +
      (r.skipped ? ' (' + r.skipped + ' déjà là)' : '')
    : 'Rien de nouveau : tout était déjà importé');
  if (a.issues) note('warn', plural2(a.issues, 'rush mis de côté', 'rushes mis de côté') + ' (flou, sombre, tremblé…) : vous pourrez les reprendre');
}

async function doAnalyze() {
  const r = await guideJob('/api/events/analyze', {},
    { title: 'Analyse des rushes', detail: 'Netteté, exposition, tremblé, présence des personnes.' });
  note(r.issues ? 'warn' : 'ok', r.issues ? plural2(r.issues, 'rush mis de côté', 'rushes mis de côté') : 'Rushes analysés, aucun problème');
}

async function doMoments(count) {
  const r = await guideJob('/api/events/moments', { count: count || 6 },
    { title: 'Recherche des moments forts', detail: 'Rexo compare les passages les plus vivants de chaque rush gardé.' });
  note('ok', plural2((r.moments || []).length, 'moment choisi', 'moments choisis') + ' : à vous de valider');
}

async function doPrepare(only) {
  const body = { recipe: 'tout' };
  const music = $('#gd-music') ? $('#gd-music').value : '';
  if (music) { body.music = music; body.keep_sound = $('#gd-keep-sound').checked; }
  if (only) body.only = only;
  GD_LAST_DONE = 'Préparation des vidéos';
  const r = await guideJob('/api/events/studio', body,
    { title: only ? 'Nouvelle version' : 'Fabrication des vidéos', detail: 'EffectCraft enchaîne les moments, pose les titres et le carton de fin ; Rexo pose la musique. Vous pouvez quitter cet écran : une notification vous prévient.' });
  const failed = Object.keys(r.failed || {});
  note(failed.length ? 'warn' : 'ok', plural2(Object.keys(r.done || {}).length, 'vidéo prête', 'vidéos prêtes') +
    (failed.length ? ' — en échec : ' + failed.join(', ') + ' (voir le journal technique)' : ''));
}

async function doFilmcraft() {
  const r = await guideJob('/api/events/filmcraft', {},
    { title: 'Envoi dans FilmCraft', detail: 'Création du projet : rushes gardés dans l’ordre du tournage, rendus rangés dans leurs chutiers.' });
  note('ok', 'Projet FilmCraft créé' + (r.clips ? ' : ' + plural2(r.clips, 'rush', 'rushes') : '') +
    (r.renders ? ', ' + plural2(r.renders, 'rendu', 'rendus') : ''));
}

async function pickAndImport() {
  let path = '';
  try { path = (await post('/api/pick-folder', {})).path; } catch (e) { toast(e.message, true); return; }
  if (path) runStep(() => doImport(path).then(autoAfterImport));
}

async function autoAfterImport() {
  await loadDerush();
  if ((EVD.parcours || {}).todo === 'analyser') await doAnalyze();
  // Puis l'ecran « Rushes a garder » : le photographe valide le tri avant les moments forts
}

async function savePath(changes, message) {
  try {
    await post('/api/events/parcours', Object.assign({ id: EVD.id }, changes));
    if (message) note('ok', message);
  } catch (e) { note('err', e.message); }
  GD.review = -1;
  await loadDerush();
}

/* -- rendu ---------------------------------------------------------------- */
function renderGuide() {
  if (!EVD.id || !$('#view-event').classList.contains('guided')) return;
  const st = EVD.parcours || { step: 0, todo: 'importer', made: {} };
  renderStepper(st);
  const screen = $('#gd-screen');
  if (GD.running) { screen.innerHTML = runningHtml(); setRun(GD.run.progress, GD.run.step); return; }
  if (GD.review >= 0) { screen.innerHTML = reviewHtml(GD.review); return; }
  // Rien a decider : la suite part seule (une fois par ecran, pas en boucle apres un echec)
  const autoKey = EVD.id + ':' + st.todo;
  if ((st.todo === 'analyser' || st.todo === 'chercher') && !GD.auto[autoKey] && !GD.error) {
    GD.auto[autoKey] = true;
    runStep(st.todo === 'analyser' ? doAnalyze : () => doMoments(6));
    return;
  }
  screen.innerHTML = (GD.error ? errorHtml() : '') + screenHtml(st);
  if (st.todo === 'importer') loadGuideSources();
}

function renderStepper(st) {
  $('#gd-steps').innerHTML = GD_STEPS.map((label, i) => {
    const done = i < st.step || (i === 5 && st.todo === 'fini');
    const current = i === st.step && !(i === 5 && st.todo === 'fini');
    const reviewing = i === GD.review;
    const cls = done ? 'done' : (current ? 'current' : 'todo');
    return '<li><button type="button" class="gd-step ' + cls + (reviewing ? ' reviewing' : '') + '" data-step="' + i + '"' +
      (done ? '' : ' disabled') + (current ? ' aria-current="step"' : '') + '>' +
      '<span class="dot">' + (done ? '✓' : (i + 1)) + '</span>' + escapeHtml(label) + '</button></li>';
  }).join('<li class="sep" aria-hidden="true"></li>');
}

$('#gd-steps').addEventListener('click', (ev) => {
  const b = ev.target.closest('.gd-step');
  if (!b || b.disabled || GD.running) return;
  GD.review = Number(b.dataset.step);
  renderGuide();
});

function runningHtml() {
  const r = GD.run;
  return '<section class="gd-center">' +
    '<p class="gd-kicker">Rexo travaille</p>' +
    '<h2>' + escapeHtml(r.title) + '</h2>' +
    '<p class="gd-lead">' + escapeHtml(r.detail || '') + '</p>' +
    '<div class="gd-bar" id="gd-run-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"><div id="gd-run-fill"></div></div>' +
    '<p class="tiny muted" id="gd-run-pct"></p>' +
    '<p class="tiny muted gd-later">Vous pouvez quitter cet écran : Rexo continue.</p></section>';
}

function errorHtml() {
  return '<div class="gd-error" role="alert"><b>Cela n’a pas marché :</b> ' + escapeHtml(GD.error) +
    ' <button type="button" class="btn btn-sec btn-small" data-gd="retry">Réessayer</button>' +
    ' <button type="button" class="btn btn-sec btn-small" data-gd="expert">Ouvrir le mode expert</button></div>';
}

function bigButton(action, label) {
  return '<button type="button" class="btn btn-primary gd-big" data-gd="' + action + '">' + label + '</button>';
}

function screenHtml(st) {
  const ev = EVD.event || {};
  switch (st.todo) {
    case 'importer':
      return '<section class="gd-center"><h2>Importez les rushes et les photos</h2>' +
        '<p class="gd-lead">Branchez la carte mémoire, ou choisissez le dossier où se trouvent les fichiers.</p>' +
        '<div class="gd-drop"><div id="gd-sources" class="gd-sources"><span class="muted">Recherche des cartes…</span></div>' +
        '<button type="button" class="btn btn-sec" data-gd="pick">Choisir un dossier…</button></div>' +
        '<p class="tiny muted">Ensuite, Rexo copie, vérifie et trie tout seul : vous n’interviendrez que pour choisir.</p></section>';
    case 'garder':
      return rushesHtml();
    case 'valider':
      return momentsHtml();
    case 'choisir':
      return photosHtml();
    case 'preparer':
    case 'completer':
      return prepareHtml(ev, st);
    case 'envoyer':
      return rendersHtml(true);
    case 'fini':
      return '<section class="gd-center"><div class="gd-ok-mark" aria-hidden="true">✓</div>' +
        '<h2>' + (st.filmcraft ? 'Le projet est dans FilmCraft' : 'Rexo a fini sa part') + '</h2>' +
        '<p class="gd-lead">À vous : montage du film, effets et étalonnage dans FilmCraft.' +
        (st.filmcraft ? ' Projet : ' + escapeHtml(st.filmcraft) : '') + '</p>' +
        '<div class="gd-actions">' + (st.filmcraft ? bigButton('filmcraft', 'Renvoyer dans FilmCraft') : '') +
        '<button type="button" class="btn btn-sec" data-gd="home">Retour aux événements</button></div>' +
        rendersHtml(false) + '</section>';
    default:
      return '<section class="gd-center"><p class="gd-lead">Un instant…</p></section>';
  }
}

function rushesHtml() {
  const kept = EVD.clips.filter((c) => c.kept).length;
  const tiles = EVD.clips.map((c) => {
    const why = (c.issues || []).map((k) => EVD.issues[k] || k).join(', ');
    const src = c.proxy || c.path;
    return '<div class="gd-tile' + (c.kept ? '' : ' off') + '">' +
      '<video preload="none" muted playsinline controls poster="' + (c.thumb ? fileUrl(c.thumb) : '') + '" src="' + fileUrl(src) + '"></video>' +
      '<div class="gd-tile-foot"><div class="gd-tile-txt"><b dir="auto">' + escapeHtml(c.name) + '</b><span class="tiny ' +
      (why ? 'gd-why' : 'muted') + '">' + fmtTime(c.duration || 0) + (why ? ' · ' + escapeHtml(why) : ' · bon') + '</span></div>' +
      '<button type="button" class="btn btn-small ' + (c.kept ? 'gd-on' : 'btn-sec') + '" data-gd="rush" data-rel="' + escapeHtml(c.rel) +
      '" aria-pressed="' + !!c.kept + '">' + (c.kept ? 'Gardé' : 'Écarté') + '</button></div></div>';
  }).join('');
  const out = EVD.clips.length - kept;
  return '<section><h2>Les rushes à garder pour le film</h2>' +
    '<p class="gd-lead">Rexo a écarté ' + plural2(out, 'rush', 'rushes') + ' (flou, sombre, tremblé, trop court). Reprenez ou écartez ce que vous voulez. ' +
    plural2(kept, 'gardé', 'gardés') + ' sur ' + EVD.clips.length + '. Les débuts et fins inutilisables seront coupés tout seuls.</p>' +
    '<div class="gd-grid">' + tiles + '</div>' +
    '<div class="gd-actions">' + bigButton('rushes-ok', 'Valider et continuer →') + '</div></section>';
}

function momentKey(m) { return m.rel + '@' + Number(m.start || 0).toFixed(2); }

function momentsHtml() {
  const list = (EVD.moments && EVD.moments.moments) || [];
  const keyset = list.map(momentKey).join('|');
  if (GD.keepFor !== EVD.id + keyset) { GD.keep = new Set(list.map(momentKey)); GD.keepFor = EVD.id + keyset; }
  const thumbs = {};
  EVD.clips.forEach((c) => { thumbs[c.rel] = c; });
  const tiles = list.map((m) => {
    const k = momentKey(m);
    const on = GD.keep.has(k);
    const clip = thumbs[m.rel] || {};
    const src = clip.proxy || clip.path;
    return '<div class="gd-tile' + (on ? '' : ' off') + '">' +
      (src ? '<video preload="none" muted playsinline controls poster="' + (clip.thumb ? fileUrl(clip.thumb) : '') + '" src="' +
        fileUrl(src) + '#t=' + Number(m.start).toFixed(1) + ',' + Number(m.end).toFixed(1) + '"></video>' : '<div class="gd-ph"></div>') +
      '<div class="gd-tile-foot"><div class="gd-tile-txt"><b dir="auto">' + escapeHtml(m.name) + '</b><span class="tiny muted">' +
      fmtTime(m.start) + ' – ' + fmtTime(m.end) + ' · personnes ' + Math.round(100 * (m.people || 0)) + ' %</span></div>' +
      '<button type="button" class="btn btn-small ' + (on ? 'gd-on' : 'btn-sec') + '" data-gd="moment" data-key="' + escapeHtml(k) +
      '" aria-pressed="' + on + '">' + (on ? 'Gardé' : 'Retiré') + '</button></div></div>';
  }).join('');
  return '<section><h2>Voici les ' + list.length + ' meilleurs moments pour le générique</h2>' +
    '<p class="gd-lead">Regardez-les, retirez ceux qui ne vous plaisent pas. ' + plural2(GD.keep.size, 'gardé', 'gardés') + '.</p>' +
    '<div class="gd-grid">' + tiles + '</div>' +
    '<div class="gd-actions">' + bigButton('moments-ok', 'Valider et continuer →') +
    '<button type="button" class="btn btn-sec" data-gd="moments-more">Chercher plus de moments</button></div></section>';
}

function photosHtml() {
  if (!EVD.photos.length) {
    return '<section class="gd-center"><h2>Aucune photo dans cet événement</h2>' +
      '<p class="gd-lead">Le clip 3D a besoin d’une photo des mariés en pied. Importez le dossier des photos, ou continuez sans clip 3D.</p>' +
      '<div class="gd-actions">' + bigButton('pick', 'Importer les photos…') +
      '<button type="button" class="btn btn-sec" data-gd="no-clip">Continuer sans clip 3D</button></div></section>';
  }
  const chosen = EVD.photos.filter((p) => p.montage).length;
  const tiles = EVD.photos.map((p) =>
    '<button type="button" class="gd-photo' + (p.montage ? ' on' : '') + '" data-gd="photo" data-rel="' + escapeHtml(p.rel) +
    '" aria-pressed="' + !!p.montage + '">' +
    (p.thumb ? '<img loading="lazy" src="' + fileUrl(p.thumb) + '" alt="">' : '<span class="gd-ph"></span>') +
    '<span class="tiny">' + (p.montage ? 'Choisie' : escapeHtml(p.name)) + '</span></button>').join('');
  return '<section><h2>Quelle photo des mariés pour le clip 3D ?</h2>' +
    '<p class="gd-lead">Choisissez une photo en pied (la première choisie va dans l’animation). ' + plural2(chosen, 'choisie', 'choisies') + '.</p>' +
    '<div class="gd-grid gd-grid-photos">' + tiles + '</div>' +
    '<div class="gd-actions">' + bigButton('photos-ok', 'Valider et continuer →') +
    '<button type="button" class="btn btn-sec" data-gd="no-clip">Pas de clip 3D pour cet événement</button>' +
    '<button type="button" class="btn btn-sec" data-gd="pick">Importer d’autres photos…</button></div></section>';
}

function prepareHtml(ev, st) {
  const musics = (EVD.musics || []).map((m) => '<option value="' + escapeHtml(m.id) + '">' + escapeHtml(m.name) + '</option>').join('');
  const items = [['Générique', '16:9, moments forts en fondu, titre', st.made.generique],
    ['Teaser vertical', '9:16, cadré sur les personnes', st.made.teaser]];
  if (st.want_clip) items.push(['Clip 3D', 'photo choisie, animation de la bibliothèque', st.made.clip]);
  return '<section class="gd-center"><h2>' + (st.todo === 'completer' ? 'Il reste des vidéos à faire' : 'Tout est prêt pour le montage') + '</h2>' +
    '<p class="gd-lead">Titre : « ' + escapeHtml(ev.names || '') + ' » — ' + escapeHtml(evDate(ev.date || '').text || '') + '</p>' +
    '<div class="gd-cards">' + items.map((it) => '<div class="gd-card"><b>' + it[0] + (it[2] ? ' ✓' : '') + '</b><span class="tiny muted">' +
      (it[2] ? 'déjà prêt' : it[1]) + '</span></div>').join('') + '</div>' +
    '<details class="gd-adjust"><summary>Ajuster… (musique)</summary>' +
    '<label class="field"><span>Musique</span><select id="gd-music"><option value="">Sans musique (à poser dans FilmCraft)</option>' + musics + '</select></label>' +
    '<label class="params-check tiny"><input type="checkbox" id="gd-keep-sound"> Garder le son des rushes sous la musique</label></details>' +
    '<div class="gd-actions">' + bigButton('prepare', st.todo === 'completer' ? 'Faire les vidéos manquantes' : 'Tout préparer') + '</div>' +
    '<p class="tiny muted">Une quinzaine de minutes : une notification du Mac vous prévient à la fin.</p></section>';
}

function rendersHtml(withSend) {
  const rows = EVD.renders.filter((r) => GD_RENDER_KEYS[r.kind]);
  const seen = {};
  const latest = rows.filter((r) => { if (seen[r.kind]) return false; seen[r.kind] = true; return true; });
  const cards = latest.map((r) =>
    '<div class="gd-tile"><video preload="metadata" controls playsinline src="' + fileUrl(r.path) + '"></video>' +
    '<div class="gd-tile-foot"><div class="gd-tile-txt"><b>' + escapeHtml(r.kind) + '</b><span class="tiny muted">' + escapeHtml(r.name) + '</span></div>' +
    '<button type="button" class="btn btn-sec btn-small" data-gd="redo" data-key="' + GD_RENDER_KEYS[r.kind] + '">Refaire</button></div></div>').join('');
  return (withSend ? '<section><h2>Vos vidéos sont prêtes</h2><p class="gd-lead">Regardez-les. Si l’une ne vous plaît pas, refaites-la seule ; sinon, envoyez tout dans FilmCraft.</p>' : '<section>') +
    '<div class="gd-grid gd-grid-wide">' + cards + '</div>' +
    (withSend ? '<div class="gd-actions">' + bigButton('filmcraft', 'Envoyer dans FilmCraft →') + '</div>' : '') + '</section>';
}

const REVIEW = [
  ['Les vidéos et les photos sont copiées et vérifiées.', 'pick', 'Importer un autre dossier…'],
  ['Les rushes sont analysés et triés.', 'rushes-redo', 'Revoir les rushes gardés'],
  ['Les moments forts du générique sont choisis.', 'moments-redo', 'Chercher à nouveau les moments'],
  ['Les photos du clip 3D sont choisies.', 'photos-redo', 'Changer les photos'],
  ['Le générique, le teaser et le clip 3D sont prêts.', 'prepare-all', 'Refaire toutes les vidéos'],
  ['Le projet est dans FilmCraft.', 'filmcraft', 'Renvoyer dans FilmCraft']];

function reviewHtml(i) {
  return '<section class="gd-center"><p class="gd-kicker ok">Étape terminée</p><h2>' + escapeHtml(GD_STEPS[i]) + '</h2>' +
    '<p class="gd-lead">' + escapeHtml(REVIEW[i][0]) + '</p><div class="gd-actions">' +
    bigButton('back', 'Revenir à l’étape en cours') +
    '<button type="button" class="btn btn-sec" data-gd="' + REVIEW[i][1] + '">' + REVIEW[i][2] + '</button></div></section>';
}

async function loadGuideSources() {
  const box = $('#gd-sources');
  if (!box) return;
  try {
    const list = (await api('/api/sources')).sources || [];
    box.innerHTML = list.length ? list.map((s) =>
      '<button type="button" class="btn btn-primary gd-big" data-gd="import-card" data-path="' + escapeHtml(s.path) + '">Importer la carte ' +
      escapeHtml(s.name || s.label || s.path) + '</button>').join('') : '<span class="muted">Aucune carte branchée.</span>';
  } catch (e) { box.innerHTML = '<span class="muted">Aucune carte branchée.</span>'; }
}

/* -- actions ------------------------------------------------------------- */
$('#gd-screen').addEventListener('click', async (ev) => {
  const b = ev.target.closest('[data-gd]');
  if (!b || GD.running) return;
  const act = b.dataset.gd;
  GD.error = act === 'retry' ? null : GD.error;
  switch (act) {
    case 'retry': GD.auto = {}; GD.error = null; renderGuide(); break;
    case 'expert': setExpert(true); break;
    case 'home': showView('events'); break;
    case 'back': GD.review = -1; renderGuide(); break;
    case 'pick': GD.review = -1; pickAndImport(); break;
    case 'import-card': GD.error = null; runStep(() => doImport(b.dataset.path).then(autoAfterImport)); break;
    case 'reanalyze':
      GD.review = -1;
      runStep(() => guideJob('/api/events/analyze', { force: true }, { title: 'Analyse des rushes', detail: 'Nouvelle analyse de tous les rushes.' })
        .then(() => note('ok', 'Rushes analysés à nouveau')));
      break;
    case 'rush': {
      const c = EVD.clips.find((x) => x.rel === b.dataset.rel);
      try { await post('/api/events/keep', { id: EVD.id, rel: b.dataset.rel, keep: !(c && c.kept) }); } catch (e) { toast(e.message, true); }
      await loadDerush();
      break;
    }
    case 'rushes-ok': {
      const n = EVD.clips.filter((c) => c.kept).length;
      if (!n) { toast('Gardez au moins un rush', true); return; }
      try { await post('/api/events/parcours', { id: EVD.id, rushes_ok: true, moments_ok: false }); } catch (e) { note('err', e.message); return; }
      note('ok', plural2(n, 'rush gardé', 'rushes gardés') + ' pour le film');
      runStep(() => doMoments(6));
      break;
    }
    case 'rushes-redo': savePath({ rushes_ok: false, moments_ok: false }, ''); break;
    case 'moment': {
      const k = b.dataset.key;
      if (GD.keep.has(k)) GD.keep.delete(k); else GD.keep.add(k);
      renderGuide();
      break;
    }
    case 'moments-ok':
      if (!GD.keep.size) { toast('Gardez au moins un moment', true); return; }
      savePath({ keep_moments: Array.from(GD.keep), moments_ok: true }, plural2(GD.keep.size, 'moment gardé', 'moments gardés') + ' pour le générique');
      break;
    case 'moments-more': runStep(() => doMoments(10)); break;
    case 'moments-redo':
      GD.review = -1;
      await post('/api/events/parcours', { id: EVD.id, moments_ok: false }).catch(() => {});
      runStep(() => doMoments(6));
      break;
    case 'photo': {
      const p = EVD.photos.find((x) => x.rel === b.dataset.rel);
      try { await post('/api/events/photo', { id: EVD.id, rel: b.dataset.rel, montage: !(p && p.montage) }); } catch (e) { toast(e.message, true); }
      await loadDerush();
      break;
    }
    case 'photos-ok': {
      const n = EVD.photos.filter((p) => p.montage).length;
      savePath({ photos_ok: true, no_clip: !n }, n ? plural2(n, 'photo choisie', 'photos choisies') + ' pour le clip 3D' : 'Pas de clip 3D pour cet événement');
      break;
    }
    case 'no-clip': savePath({ photos_ok: true, no_clip: true }, 'Pas de clip 3D pour cet événement'); break;
    case 'photos-redo': savePath({ photos_ok: false }, ''); break;
    case 'prepare': runStep(() => doPrepare(null)); break;
    case 'prepare-all': GD.review = -1; runStep(() => doPrepare(null)); break;
    case 'redo': runStep(() => doPrepare([b.dataset.key])); break;
    case 'filmcraft': GD.review = -1; runStep(doFilmcraft); break;
    default: break;
  }
});

function guideOpened() {
  GD.review = -1;
  GD.error = null;
  GD.auto = {};
  applyMode();
  const last = journal()[0];
  showMemo(last || null);
  if (!last) $('#gd-memo').classList.add('hidden');
  $('#gd-journal').classList.add('hidden');
  reattach();
}

applyMode();

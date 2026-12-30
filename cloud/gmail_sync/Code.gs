/** @OnlyCurrentDoc */

const SYNC_HANDLER = 'synchroniserGmailSmartNotify';
const SYNC_CHECKPOINT = 'gmailSyncCheckpoint';
const DAY_SECONDS = 86400;
const PAGE_SIZE = 20;
const BODY_LIMIT = 200000;
const BODY_CELL_SIZE = 40000;
const MESSAGE_ID = /^[a-zA-Z0-9_-]{1,200}$/u;
const COLUMNS = [
  'Identifiant Gmail', 'Reçu le', 'Priorité', 'Confiance', 'Urgence', 'Action',
  'Objet', 'Expéditeur', 'Original Gmail', 'Langue', 'État du texte',
  'Texte 1', 'Texte 2', 'Texte 3', 'Texte 4', 'Texte 5', 'Pièces jointes', 'Modèle',
];

function installerSynchronisationSmartNotify() {
  const lock = LockService.getScriptLock();
  lock.waitLock(5000);
  try {
    const profile = gmailProfile();
    const { archive, status } = getCloudSheets();
    if (archive.getLastRow() === 0) {
      archive.getRange(1, 1, 1, COLUMNS.length).setValues([COLUMNS]).setFontWeight('bold');
      archive.setFrozenRows(1);
      archive.hideColumns(12, 7);
    }
    const props = PropertiesService.getScriptProperties();
    if (!props.getProperty(SYNC_CHECKPOINT)) {
      const now = Math.floor(Date.now() / 1000);
      saveCheckpoint(props, { cursor: profile.historyId, startedAt: now, lastSync: now });
    }
    if (!ScriptApp.getProjectTriggers().some(trigger => trigger.getHandlerFunction() === SYNC_HANDLER)) {
      ScriptApp.newTrigger(SYNC_HANDLER).timeBased().everyMinutes(5).create();
    }
    status.getRange('A1:B3').setValues([
      ['Synchronisation Gmail', 'Activée'],
      ['Dernier passage', 'En attente du premier passage automatique'],
      ['Mails archivés', archive.getLastRow() - 1],
    ]);
    SpreadsheetApp.flush();
  } finally {
    lock.releaseLock();
  }
}

function synchroniserGmailSmartNotify() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) return;
  try {
    const props = PropertiesService.getScriptProperties();
    const snapshot = props.getProperty(SYNC_CHECKPOINT);
    if (!snapshot) throw new Error('Exécute d’abord installerSynchronisationSmartNotify.');
    const profile = gmailProfile();
    const { archive, status } = getCloudSheets();
    let state = JSON.parse(snapshot);
    try {
      const model = readClassifier();
      for (let page = 0; page < 3; page++) {
        const next = readSyncPage(state, profile);
        state = next.state;
        if (next.reset) {
          saveCheckpoint(props, state);
          continue;
        }
        appendMessages(archive, next.ids, model);
        SpreadsheetApp.flush();
        saveCheckpoint(props, state);
        if (!state.pageToken) break;
      }
      status.getRange('A1:B3').setValues([
        ['Synchronisation Gmail', state.pageToken || state.backfill ? 'Rattrapage en cours' : 'Active'],
        ['Dernier passage', new Date()],
        ['Mails archivés', archive.getLastRow() - 1],
      ]);
    } catch (error) {
      status.getRange('A1:B2').setValues([
        ['Synchronisation Gmail', 'Erreur. Nouvel essai au prochain passage.'],
        ['Dernier essai', new Date()],
      ]);
      throw error;
    }
  } finally {
    lock.releaseLock();
  }
}

function gmailProfile() {
  const profile = Gmail.Users.getProfile('me');
  if (String(profile.emailAddress).toLowerCase() !== GMAIL_OWNER.toLowerCase()) {
    throw new Error('Ouvre le projet dans le compte Gmail associé à SmartNotify.');
  }
  return { historyId: historyId(profile.historyId) };
}

function historyId(value) {
  if (!/^\d{1,24}$/u.test(String(value))) throw new Error('Curseur Gmail manquant ou invalide.');
  return String(value);
}

function getCloudSheets() {
  const file = SpreadsheetApp.getActiveSpreadsheet();
  if (!file) throw new Error('Crée le script depuis le classeur privé SmartNotify.');
  const archive = file.getSheetByName('Historique Gmail') || file.insertSheet('Historique Gmail');
  const status = file.getSheetByName('Synchronisation') || file.insertSheet('Synchronisation');
  if (archive.getLastRow() && archive.getRange(1, 1).getValue() !== COLUMNS[0]) {
    throw new Error('L’onglet Historique Gmail contient déjà un autre historique.');
  }
  const statusTitle = status.getRange('A1').getValue();
  if (statusTitle && statusTitle !== 'Synchronisation Gmail') {
    throw new Error('L’onglet Synchronisation est déjà utilisé.');
  }
  return { archive, status };
}

function saveCheckpoint(props, state) {
  props.setProperty(SYNC_CHECKPOINT, JSON.stringify(state));
}

function isMissing(error) {
  return /\b404\b|not found|introuvable/u.test(String(error).toLowerCase());
}

function readSyncPage(state, profile) {
  const paging = { maxResults: PAGE_SIZE };
  if (state.pageToken) paging.pageToken = state.pageToken;
  const base = { ...state, pageToken: null };
  const next = response => {
    if (response.nextPageToken && response.nextPageToken === state.pageToken) {
      throw new Error('Gmail a répété un jeton de pagination.');
    }
    return response.nextPageToken || null;
  };
  let response;
  try {
    if (state.backfill) {
      response = Gmail.Users.Messages.list('me', {
        ...paging, labelIds: ['INBOX'], q: `after:${state.backfill.since - 1}`,
      });
      const pageToken = next(response);
      const ids = (response.messages || []).map(message => message.id);
      return { ids, state: pageToken ? { ...base, pageToken } : {
        ...base, backfill: null, cursor: state.backfill.anchor, lastSync: state.backfill.at,
      } };
    }
    response = Gmail.Users.History.list('me', {
      ...paging, startHistoryId: state.cursor, labelId: 'INBOX', historyTypes: ['messageAdded', 'labelAdded'],
    });
  } catch (error) {
    if (state.pageToken && /\b400\b|invalid (?:argument|page token|value)/iu.test(String(error))) {
      return { reset: true, state: base };
    }
    if (state.backfill || !isMissing(error)) throw error;
    return { reset: true, state: { ...base, backfill: {
      anchor: profile.historyId, since: Math.max(state.startedAt, state.lastSync - DAY_SECONDS),
      at: Math.floor(Date.now() / 1000),
    } } };
  }
  const ids = [];
  for (const event of response.history || []) {
    for (const change of event.messagesAdded || []) ids.push(change.message.id);
    for (const change of event.labelsAdded || []) {
      if ((change.labelIds || []).includes('INBOX')) ids.push(change.message.id);
    }
  }
  const pageToken = next(response);
  return { ids, state: pageToken ? { ...base, pageToken } : {
    ...base, cursor: historyId(response.historyId), lastSync: Math.floor(Date.now() / 1000),
  } };
}

function appendMessages(archive, ids, model) {
  const lastRow = archive.getLastRow();
  const existing = lastRow > 1 ? archive.getRange(2, 1, lastRow - 1, 1) : null;
  const rows = [];
  for (const id of new Set(ids)) {
    if (typeof id !== 'string' || !MESSAGE_ID.test(id)) continue;
    const key = `id:${id}`;
    if (existing && existing.createTextFinder(key).matchEntireCell(true).findNext()) continue;
    let message;
    try {
      message = Gmail.Users.Messages.get('me', id, { format: 'full' });
    } catch (error) {
      if (isMissing(error)) continue;
      throw error;
    }
    const mail = readMail(message);
    if (!mail) continue;
    const score = classifyMail(model, mail);
    const chunks = Array.from({ length: 5 }, (_, i) => cellText(
      mail.text.slice(i * BODY_CELL_SIZE, (i + 1) * BODY_CELL_SIZE),
    ));
    rows.push([
      key, mail.received, score.priority, score.confidence, score.urgency, score.action,
      cellText(mail.subject), cellText(mail.sender), mail.link, score.language, mail.state,
      ...chunks, mail.attachments, model.version,
    ]);
  }
  if (!rows.length) return;
  const needed = lastRow + rows.length - archive.getMaxRows();
  if (needed > 0) archive.insertRowsAfter(archive.getMaxRows(), Math.max(100, needed));
  archive.getRange(lastRow + 1, 1, rows.length, COLUMNS.length).setValues(rows);
}

function cellText(value) {
  return value ? `'${value}` : '';
}

function readMail(message) {
  const labels = message.labelIds || [];
  if (!labels.includes('INBOX') || labels.some(label => ['TRASH', 'SPAM', 'DRAFT'].includes(label))) return null;
  const payload = message.payload || {};
  const headers = new Map();
  for (const { name, value } of payload.headers || []) {
    const key = String(name).toLowerCase();
    if (!headers.has(key)) headers.set(key, String(value || '').trim());
  }
  const sender = headers.get('from') || '';
  const address = sender.match(/<([^<>]+)>\s*$/u)?.[1] || sender;
  if (labels.includes('SENT') && headers.get('x-smartnotify-reminder') === '1' &&
      address.toLowerCase() === GMAIL_OWNER.toLowerCase()) return null;

  const plain = [], html = [], pending = [payload];
  let attachments = 0;
  for (let count = 0; pending.length && count < 256; count++) {
    const part = pending.pop();
    if (part.filename) {
      if (part.body?.attachmentId) attachments++;
      continue;
    }
    if (part.mimeType === 'message/rfc822') continue;
    pending.push(...(part.parts || []).slice().reverse());
    const data = part.body?.data;
    if (!data?.length || data.length > 2796204 || !['text/plain', 'text/html'].includes(part.mimeType)) continue;
    const bytes = typeof data === 'string'
      ? Utilities.base64DecodeWebSafe(data.padEnd(Math.ceil(data.length / 4) * 4, '=')) : data;
    if (bytes.length > 2097152) continue;
    const text = Utilities.newBlob(bytes).getDataAsString('UTF-8');
    (part.mimeType === 'text/plain' ? plain : html).push(text);
  }
  const full = plain.join('\n').trim() || stripHtml(html.join('\n')).trim();
  const text = full || String(message.snippet || '').trim();
  const received = Number(message.internalDate);
  const thread = MESSAGE_ID.test(message.threadId || '') ? message.threadId : message.id;
  return {
    subject: (headers.get('subject') || '').slice(0, 300), sender: sender.slice(0, 300),
    received: new Date(received || Date.now()), link: `https://mail.google.com/mail/?authuser=${encodeURIComponent(GMAIL_OWNER)}#all/${thread}`,
    text: text.slice(0, BODY_LIMIT), attachments,
    state: full && full.length <= BODY_LIMIT && !pending.length ? 'content_available' : text ? 'partial' : 'missing',
  };
}

function stripHtml(text) {
  const entities = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' };
  return text.replace(/<(script|style)\b[^>]*>[\s\S]*?<\/\1>/giu, '')
    .replace(/<\/?(?:p|br|li|div|tr|blockquote)\b[^>]*>/giu, '\n')
    .replace(/<[^>]*>/gu, '')
    .replace(/&(#(?:x[0-9a-f]+|\d+)|[a-z]+);/giu, (entity, name) => {
      if (!name.startsWith('#')) return Object.hasOwn(entities, name) ? entities[name] : entity;
      const value = name[1].toLowerCase() === 'x' ? parseInt(name.slice(2), 16) : Number(name.slice(1));
      return value <= 0x10ffff ? String.fromCodePoint(value) : '\ufffd';
    });
}

function readClassifier() {
  const raw = Utilities.ungzip(Utilities.newBlob(Utilities.base64Decode(CLASSIFIER_DATA)));
  const model = JSON.parse(raw.getDataAsString('UTF-8'));
  model.combining = new RegExp(`[${model.combining}]`, 'gu');
  const word = '[\\p{L}\\p{N}_]';
  const boundary = `(?:(?<!${word})(?=${word})|(?<=${word})(?!${word}))`;
  for (const [name, pattern] of Object.entries(model.signals)) {
    model.signals[name] = new RegExp(pattern.replaceAll('\\b', boundary).replaceAll('\\w', word), 'u');
  }
  return model;
}

function normalizeText(model, text) {
  const clean = text.normalize('NFKC')
    .split(/^\s*(?:--[ \t]*$|on .{1,180} wrote:\s*$|le .{1,180} a [ée]crit\s*:\s*$|[- ]*original message[- ]*$)/imu)[0]
    .split(/\r?\n/u).filter(line => !line.trimStart().startsWith('>')).join('\n')
    .normalize('NFKD').replace(model.combining, '');
  const folded = Array.from(clean, char => Object.hasOwn(model.fold, char) ? model.fold[char] : char.toLowerCase()).join('');
  return Array.from(folded.trim().replace(/\s+/gu, ' ')).slice(0, model.textLimit).join('');
}

function classifyMail(model, mail) {
  const text = normalizeText(model, `${mail.subject}\n${mail.text}`);
  const asciiWords = new Set(text.match(/[a-z]+/gu) || []);
  const french = model.french.filter(word => asciiWords.has(word)).length;
  const english = model.english.filter(word => asciiWords.has(word)).length;
  const language = /[\u0621-\u064a\u0671-\u06d3]/u.test(text) ? 'ar' : french === english ? '' : french > english ? 'fr' : 'en';
  const result = { priority: 'review', confidence: 0, urgency: 'normal', action: 'none', language };
  if (mail.state !== 'content_available' || !normalizeText(model, mail.text)) return result;
  if (model.signals.no_action.test(text)) result.urgency = 'low';
  else {
    result.urgency = model.signals.urgent.test(text) ? 'high' : 'normal';
    result.action = ['deadline', 'meeting', 'reply', 'task'].find(action => model.signals[action].test(text)) || 'none';
  }
  if ((text.match(/[\p{L}\p{N}_]+/gu) || []).length < 6) return result;
  const features = `canal_gmail urgence_${result.urgency} action_${result.action} piece_${Number(mail.attachments > 0)} ${text}`;
  const words = (features.match(/[\p{L}\p{N}_]+/gu) || []).filter(word => Array.from(word).length > 1);
  const terms = words.concat(words.slice(1).map((word, index) => `${words[index]} ${word}`));
  const ngrams = [];
  for (const word of features.split(' ')) {
    const chars = Array.from(` ${word} `);
    for (let n = 3; n <= 5; n++) {
      for (let offset = 0; offset <= Math.max(0, chars.length - n); offset++) {
        ngrams.push(chars.slice(offset, offset + n).join(''));
      }
      if (chars.length <= n) break;
    }
  }
  const scores = [...model.bias];
  addScores(scores, terms, model.words);
  addScores(scores, ngrams, model.characters);
  const max = Math.max(...scores);
  const picked = model.labels[scores.indexOf(max)];
  result.confidence = 1 / scores.reduce((sum, score) => sum + Math.exp(score - max), 0);
  if (result.confidence >= model.threshold && !(result.urgency === 'high' && picked === 'P3')) result.priority = picked;
  return result;
}

function addScores(scores, terms, vocabulary) {
  const counts = new Map();
  for (const term of terms) {
    if (Object.hasOwn(vocabulary, term)) counts.set(term, (counts.get(term) || 0) + 1);
  }
  const weighted = Array.from(counts, ([term, count]) => [vocabulary[term], count]);
  let sumSquares = 0;
  for (const entry of weighted) {
    const weight = entry[0][0] * (1 + Math.log(entry[1]));
    entry[1] = weight;
    sumSquares += weight * weight;
  }
  const norm = Math.sqrt(sumSquares);
  for (const [row, weight] of weighted) {
    for (let index = 0; index < scores.length; index++) scores[index] += (weight / norm) * row[index + 1];
  }
}

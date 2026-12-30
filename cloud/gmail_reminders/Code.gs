const SETUP = null;
const ZONE = 'Africa/Casablanca';
const DAY = 86400000;
const RETENTION_MS = 30 * DAY;
const HANDLER = 'traiterRappelsSmartNotify';
const QUERY = 'in:inbox newer_than:3d {réunion rendez-vous entretien meeting interview appointment "date limite" échéance "au plus tard" "à rendre" deadline "due on" "due by" اجتماع مهلة}';
const CUES = {
  meeting: /\b(?:reunion|rendez[- ]vous|entretien|meeting|interview|appointment)\b|اجتماع|مقابلة/iu,
  deadline: /\b(?:date limite|echeance|dernier delai|au plus tard|a rendre|avant le|deadline|due (?:on|by)|submit by)\b|اخر موعد|مهلة/iu,
};
const MONTHS = Object.fromEntries([
  'janvier january jan', 'fevrier february fev feb', 'mars march mar', 'avril april avr apr',
  'mai may', 'juin june jun', 'juillet july juil jul', 'aout august aug', 'septembre september sep sept',
  'octobre october oct', 'novembre november nov', 'decembre december dec',
].flatMap((names, index) => names.split(' ').map(name => [name, index + 1])));
const MONTH_WORD = `(?:${Object.keys(MONTHS).sort((a, b) => b.length - a.length).join('|')})`;
const MONTH_DATE = new RegExp(`\\b(?:(\\d{1,2})(?:er|st|nd|rd|th)?\\s+(${MONTH_WORD})(?:\\s+(20\\d{2}))?|(${MONTH_WORD})\\s+(\\d{1,2})(?:st|nd|rd|th)?(?:,?\\s+(20\\d{2}))?)\\b`, 'gu');
const CLOCK = /\b(?:(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b\.?|(\d{1,2})\s*(?:h\s*(\d{2})?|:\s*(\d{2})))\b|\b(midi|noon|minuit|midnight)\b/gu;

function withLock(action) {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) return;
  try { return action(PropertiesService.getScriptProperties()); }
  finally { lock.releaseLock(); }
}

function getOffsets() {
  const cfg = (SETUP && SETUP.offsets) || {};
  return {
    meetingMinutes: Number(cfg.meetingMinutes) || 30,
    deadlineHours: Number(cfg.deadlineHours) || 24,
    dateOnlyHour: Number.isInteger(cfg.dateOnlyHour) ? cfg.dateOnlyHour : 9,
    dateOnlyMinute: Number.isInteger(cfg.dateOnlyMinute) ? cfg.dateOnlyMinute : 0,
  };
}

function verifiedAccount() {
  if (!SETUP || !SETUP.account || !SETUP.marker) throw new Error('Installe le dossier préparé par SmartNotify.');
  const email = String(Gmail.Users.getProfile('me').emailAddress || '').toLowerCase();
  if (email !== SETUP.account || !/^[^<>\s@]+@[^<>\s@]+$/u.test(email)) {
    throw new Error('Ouvre Apps Script dans le compte Gmail déjà associé à SmartNotify.');
  }
  return email;
}

function reminderKey(messageId, kind) { return `r:${messageId}:${kind}`; }

function deliveryKeyFor(record) {
  if (record.deliveryKey) return String(record.deliveryKey);
  const base = record.stableId || `${record.id}:${record.kind}:${record.occurrence || 1}`;
  return `${base}:v${Number(record.version) || 1}`;
}

function findRecordByStableOrKey(props, mutation) {
  const key = reminderKey(mutation.id, mutation.kind);
  const direct = props.getProperty(key);
  if (direct) return [key, JSON.parse(direct)];
  if (mutation.stableId) {
    for (const [k, raw] of Object.entries(props.getProperties())) {
      if (!k.startsWith('r:')) continue;
      const parsed = JSON.parse(raw);
      if (parsed.stableId && parsed.stableId === mutation.stableId) return [k, parsed];
    }
  }
  return [key, null];
}

function applyMutation(props, mutation, now) {
  const [key, existing] = findRecordByStableOrKey(props, mutation);
  const incomingVersion = Math.max(1, Number(mutation.version) || 1);
  const stableId = mutation.stableId || (existing && existing.stableId) || `${mutation.id}:${mutation.kind}:${mutation.occurrence || 1}`;
  const operation = mutation.operation || (mutation.tombstone || mutation.status === 'cancelled' ? 'cancel' : 'upsert');

  if (existing) {
    const existingVersion = Math.max(1, Number(existing.version) || 1);
    if (existing.status === 'sent') {
      return {
        stableId,
        version: Math.max(existingVersion, incomingVersion),
        status: 'sent',
        applied: false,
        reason: 'already_delivered',
      };
    }
    if (existing.status === 'sending' || existing.status === 'unknown') {
      return {
        stableId,
        version: existingVersion,
        status: existing.status,
        applied: false,
        reason: 'delivery_in_progress_or_unknown',
      };
    }
    if (incomingVersion < existingVersion) {
      return {
        stableId,
        version: existingVersion,
        status: existing.status,
        applied: false,
        reason: 'stale_version',
      };
    }
    if (incomingVersion === existingVersion) {
      return {
        stableId,
        version: existingVersion,
        status: existing.status,
        applied: true,
        reason: 'idempotent_replay',
      };
    }
  }

  let nextStatus;
  if (operation === 'cancel' || mutation.tombstone || mutation.status === 'cancelled') {
    nextStatus = 'cancelled';
  } else if (operation === 'dismiss' || mutation.status === 'dismissed') {
    nextStatus = 'dismissed';
  } else if (mutation.status && ['ignored', 'sent', 'sending', 'unknown'].includes(mutation.status)) {
    nextStatus = mutation.status;
  } else {
    nextStatus = mutation.due && Number(mutation.due) > now ? 'scheduled' : 'expired';
  }

  const nextRecord = {
    ...(existing || {}),
    id: mutation.id || (existing && existing.id),
    stableId,
    kind: mutation.kind || (existing && existing.kind),
    occurrence: Number(mutation.occurrence || (existing && existing.occurrence) || 1),
    version: incomingVersion,
    deliveryKey: mutation.deliveryKey || `${stableId}:v${incomingVersion}`,
    status: nextStatus,
    tombstone: nextStatus === 'cancelled',
    due: nextStatus === 'scheduled' ? Number(mutation.due) : (existing ? existing.due : mutation.due || null),
    fire: nextStatus === 'scheduled' ? Number(mutation.fire) : (existing ? existing.fire : mutation.fire || null),
    dayOnly: mutation.dayOnly !== undefined ? Boolean(mutation.dayOnly) : Boolean(existing && existing.dayOnly),
    at: now,
  };
  props.setProperty(key, JSON.stringify(nextRecord));
  return {
    stableId,
    version: incomingVersion,
    status: nextStatus,
    applied: true,
    reason: null,
  };
}

function reconcileMutations(mutations) {
  return withLock(props => {
    verifiedAccount();
    const now = Date.now();
    const acks = [];
    for (const mutation of mutations || []) {
      acks.push(applyMutation(props, mutation, now));
    }
    return acks;
  });
}

function installerRappelsSmartNotify() {
  return withLock(props => {
    const email = verifiedAccount();
    const now = Date.now();
    for (const record of SETUP.reminders || []) {
      const normalized = {
        ...record,
        version: Math.max(1, Number(record.version) || 1),
        operation: record.tombstone || record.status === 'cancelled' ? 'cancel' : 'upsert',
      };
      const [key, existing] = findRecordByStableOrKey(props, normalized);
      if (!existing) {
        const initial = {
          ...normalized,
          stableId: normalized.stableId || `${normalized.id}:${normalized.kind}:${normalized.occurrence || 1}`,
          deliveryKey: deliveryKeyFor(normalized),
          tombstone: normalized.status === 'cancelled',
          at: normalized.at || now,
        };
        props.setProperty(key, JSON.stringify(initial));
      } else {
        // Version-aware merge: never let an older export overwrite a newer state or tombstone.
        applyMutation(props, normalized, now);
      }
    }
    if (!props.getProperty('starting')) {
      props.setProperty('starting', String(now));
    }
    if (!ScriptApp.getProjectTriggers().some(item => item.getHandlerFunction() === HANDLER)) {
      ScriptApp.newTrigger(HANDLER).timeBased().everyMinutes(5).create();
    }
    props.setProperty('enabled', '1');
    if (!props.getProperty('ready')) {
      props.setProperty('ready', 'sending');
      try {
        sendNotice(email, `SmartNotify · activation cloud ${SETUP.marker}`, 'Le déclencheur Gmail SmartNotify est installé dans ton compte Google.');
        props.setProperty('ready', 'sent');
      } catch (error) {
        props.setProperty('ready', 'unknown');
        throw error;
      }
    }
    console.info('Déclencheur SmartNotify actif dans ce compte.');
  });
}

function mettreRappelsSmartNotifyEnPause() {
  return withLock(props => {
    props.deleteProperty('enabled');
    for (const trigger of ScriptApp.getProjectTriggers()) {
      if (trigger.getHandlerFunction() === HANDLER) ScriptApp.deleteTrigger(trigger);
    }
  });
}

function traiterRappelsSmartNotify() {
  return withLock(props => {
    if (props.getProperty('enabled') !== '1') return;
    const email = verifiedAccount();
    const now = Date.now();
    // Let SmartNotify on Windows acknowledge the handover before the first delivery.
    const starts = Number(props.getProperty('starting'));
    if (now >= starts + 10 * 60000) deliverReminders(props, email, now, starts);
    scanInbox(props, now);
    if (now >= starts + 10 * 60000) deliverReminders(props, email, now, starts);
  });
}

function isSelfReminderMail(mail, subject) {
  if (header(mail, 'x-smartnotify-reminder') === '1') return true;
  if (header(mail, 'x-smartnotify-delivery-key')) return true;
  const low = String(subject || '').trim().toLowerCase();
  return low.startsWith('rappel smartnotify') || low.startsWith('smartnotify · activation cloud');
}

function scanInbox(props, now) {
  let pageToken;
  let processed = 0;
  const known = props.getProperties();
  do {
    const query = { q: QUERY, maxResults: 100 };
    if (pageToken) query.pageToken = pageToken;
    const result = Gmail.Users.Messages.list('me', query);
    for (const entry of result.messages || []) {
      const seen = `m:${entry.id}`;
      if (known[seen]) continue;
      const mail = Gmail.Users.Messages.get('me', entry.id, { format: 'full' });
      const subject = header(mail, 'subject');
      if ((mail.labelIds || []).includes('INBOX') && !isSelfReminderMail(mail, subject)) {
        const text = messageText(mail.payload);
        const changes = {};
        if (text && Number(mail.internalDate)) {
          for (const item of detect(subject, text, Number(mail.internalDate))) {
            const key = reminderKey(entry.id, item.kind);
            if (known[key] || props.getProperty(key)) continue;
            const stableId = `${entry.id}:${item.kind}:1`;
            changes[key] = JSON.stringify({
              ...item,
              id: entry.id,
              stableId,
              occurrence: 1,
              version: 1,
              deliveryKey: `${stableId}:v1`,
              tombstone: false,
              status: item.due > now ? 'scheduled' : 'ignored',
              at: now,
            });
          }
        }
        changes[seen] = String(now);
        props.setProperties(changes);
      } else {
        props.setProperty(seen, String(now));
      }
      if (++processed >= 25) return;
    }
    pageToken = result.nextPageToken;
  } while (pageToken);
  for (const [key, value] of Object.entries(known)) {
    if (key.startsWith('m:') && Number(value) < now - 5 * DAY) props.deleteProperty(key);
    if (key.startsWith('r:')) {
      const saved = JSON.parse(value);
      const keepMs = ['cancelled', 'sent', 'unknown'].includes(saved.status) ? RETENTION_MS : 5 * DAY;
      if (saved.status !== 'scheduled' && saved.at < now - keepMs) props.deleteProperty(key);
    }
  }
}

function deliverReminders(props, email, now, starts) {
  const due = Object.entries(props.getProperties()).filter(([key]) => key.startsWith('r:'))
    .map(([key, value]) => [key, JSON.parse(value)])
    .filter(([, value]) => value.status === 'scheduled' && !value.tombstone && value.fire <= now)
    .sort((a, b) => a[1].due - b[1].due);
  let sent = 0;
  const previous = due.length && now <= starts + DAY ? handoverNotices(starts) : { keys: new Set(), texts: [] };
  for (const [key, task] of due) {
    if (task.due <= now) {
      props.setProperty(key, JSON.stringify({ ...task, status: 'expired', at: now }));
      continue;
    }
    if (sent >= 15) break;
    const dkey = deliveryKeyFor(task);
    if (previous.keys.has(dkey)) {
      props.setProperty(key, JSON.stringify({ ...task, status: 'sent', at: now }));
      continue;
    }
    const mail = Gmail.Users.Messages.get('me', task.id, { format: 'metadata', metadataHeaders: ['Subject'] });
    const kind = task.kind === 'meeting' ? 'Réunion' : 'Date limite';
    const date = Utilities.formatDate(new Date(task.due), ZONE, task.dayOnly ? 'dd/MM/yyyy' : "dd/MM/yyyy 'à' HH:mm");
    const original = header(mail, 'subject') || kind;
    const localDate = date.replace(/(\d\d):(\d\d)$/u, '$1 h $2');
    if (previous.texts.includes(`${kind} prévue le ${localDate} (Casablanca).\n\nMail concerné\n${original}`)) {
      props.setProperty(key, JSON.stringify({ ...task, status: 'sent', at: now }));
      continue;
    }
    props.setProperty(key, JSON.stringify({ ...task, status: 'sending', deliveryKey: dkey, at: now }));
    let status = 'sent';
    try {
      sendNotice(
        email,
        `Rappel SmartNotify · ${kind}`,
        `${kind} le ${date} (Casablanca).\n\nMail concerné\n${original}`,
        dkey
      );
    } catch (error) {
      status = 'unknown';
      console.warn('Gmail n’a pas confirmé un envoi SmartNotify.');
    }
    props.setProperty(key, JSON.stringify({ ...task, status, deliveryKey: dkey, at: now }));
    sent += 1;
  }
}

function handoverNotices(starts) {
  const from = Math.floor((Number(SETUP.exportedAt) || starts) / 1000);
  const matches = Gmail.Users.Messages.list('me', { q: `in:sent after:${from} subject:"Rappel SmartNotify"`, maxResults: 50 });
  const keys = new Set();
  const texts = [];
  for (const item of matches.messages || []) {
    const mail = Gmail.Users.Messages.get('me', item.id, { format: 'full' });
    if (header(mail, 'x-smartnotify-reminder') !== '1') continue;
    const dkey = header(mail, 'x-smartnotify-delivery-key');
    if (dkey) keys.add(dkey);
    texts.push(messageText(mail.payload).trim());
  }
  return { keys, texts };
}

function header(mail, name) {
  const fields = (mail.payload && mail.payload.headers) || [];
  const row = fields.find(field => field.name.toLowerCase() === name);
  return row ? String(row.value || '') : '';
}

function sendNotice(email, subject, text, deliveryKey) {
  const label = Utilities.base64Encode(subject, Utilities.Charset.UTF_8);
  const body = Utilities.base64Encode(text, Utilities.Charset.UTF_8).match(/.{1,76}/gu).join('\r\n');
  const headers = [
    `From: ${email}`, `To: ${email}`, `Subject: =?UTF-8?B?${label}?=`,
    'MIME-Version: 1.0', 'Content-Type: text/plain; charset=UTF-8',
    'Content-Transfer-Encoding: base64', 'X-SmartNotify-Reminder: 1',
  ];
  if (deliveryKey) headers.push(`X-SmartNotify-Delivery-Key: ${deliveryKey}`);
  headers.push('Importance: high', '', body);
  const mime = headers.join('\r\n');
  Gmail.Users.Messages.send({ raw: Utilities.base64EncodeWebSafe(mime, Utilities.Charset.UTF_8) }, 'me');
}

function messageText(payload) {
  const plain = [], html = [], queue = [payload];
  for (let count = 0; queue.length && count < 200; count++) {
    const part = queue.pop();
    if (!part || part.filename || part.mimeType === 'message/rfc822') continue;
    if (part.parts) queue.push(...part.parts.slice().reverse());
    if (!part.body || !part.body.data || part.body.data.length > 280000) continue;
    if (!['text/plain', 'text/html'].includes(part.mimeType)) continue;
    const data = part.body.data;
    const bytes = typeof data === 'string'
      ? Utilities.base64DecodeWebSafe(data.padEnd(Math.ceil(data.length / 4) * 4, '='))
      : data;
    const text = Utilities.newBlob(bytes).getDataAsString('UTF-8');
    (part.mimeType === 'text/plain' ? plain : html).push(text);
  }
  return (plain.join('\n').trim() || html.join('\n').replace(/<blockquote\b[^>]*>[\s\S]*?<\/blockquote>/giu, '')
    .replace(/<\/(?:p|div|tr)>|<br\s*\/?>/giu, '\n').replace(/<[^>]*>/gu, ' ')
    .replace(/&nbsp;|&#160;/gu, ' ').replace(/&amp;/gu, '&')).slice(0, 12000);
}

function folded(text) {
  return text.replace(/\bEST\b/gu, 'eastern time').toLowerCase().normalize('NFKD').replace(/\p{M}/gu, '')
    .replace(/[٠-٩۰-۹]/gu, digit => String(digit.charCodeAt(0) & 15));
}

function detect(subject, body, anchor) {
  const current = body.split(/^\s*(?:--\s*$|on .{1,180} wrote:\s*$|le .{1,180} a écrit\s*:\s*$|[- ]*original message[- ]*$)/imu)[0]
    .split(/\r?\n/gu).filter(line => !line.trimStart().startsWith('>')).join('\n');
  const text = folded(`${subject}\n${current}`).replace(/(?:https?:\/\/|www\.)\S+/gu, ' ');
  const parts = text.split(/\n+|(?<=[.!?])\s+(?=[^\W\d_])/gu);
  const active = Object.entries(CUES).map(([kind, cue]) => [kind, parts.filter(part => cue.test(part))]).filter(([, sections]) => sections.length);
  const found = [];
  for (const [kind, sections] of active) {
    let evidence = sections.join(' ');
    try {
      if (!dates(evidence, anchor).size && active.length === 1 && text.length < 1200) evidence = text;
      const item = exactReminder(evidence, kind, anchor);
      if (item) found.push(item);
    } catch (_) { /* An impossible or ambiguous date is left for manual review. */ }
  }
  return found;
}

function dates(text, anchor) {
  const localDay = Utilities.formatDate(new Date(anchor), ZONE, 'yyyy-MM-dd');
  const year = Number(localDay.slice(0, 4));
  const found = new Set();
  function put(y, m, d, explicitYear) {
    let value = Date.UTC(y, m - 1, d);
    if (new Date(value).getUTCDate() !== d || new Date(value).getUTCMonth() !== m - 1) throw Error('Invalid calendar day.');
    if (!explicitYear && Date.parse(localDay) - value >= 180 * DAY) value = Date.UTC(y + 1, m - 1, d);
    found.add(new Date(value).toISOString().slice(0, 10));
  }
  for (const [, y, m, d] of text.matchAll(/(?<!\d)(20\d\d)-(\d{2})-(\d{2})(?!\d)/gu)) put(+y, +m, +d, true);
  for (const [, first, second, y] of text.matchAll(/(?<![\d/])(\d{1,2})\/(\d{1,2})(?:\/(20\d\d))?(?![\d/])/gu)) {
    const a = Number(first), b = Number(second);
    if (a !== b && a <= 12 && b <= 12) throw Error('Ambiguous calendar day.');
    put(y ? +y : year, a > 12 ? b : a, a > 12 ? a : b, Boolean(y));
  }
  for (const [, d, m, y, pm, pd, py] of text.matchAll(MONTH_DATE)) put(y || py ? +(y || py) : year, MONTHS[m || pm], +(d || pd), Boolean(y || py));
  for (const word of text.match(/apres-demain|day after tomorrow|بعد غد|\bdemain\b|\btomorrow\b|aujourd['’]hui|\btoday\b|اليوم|غدا/gu) || []) {
    const delay = ['apres-demain', 'day after tomorrow', 'بعد غد'].includes(word) ? 2 : Number(['demain', 'tomorrow', 'غدا'].includes(word));
    found.add(new Date(Date.parse(localDay) + delay * DAY).toISOString().slice(0, 10));
  }
  return found;
}

function exactReminder(evidence, kind, receivedAt) {
  if (/\b(?:reporte[es]*|annule[es]*|postpon\w+|reschedul\w+|cancel\w+|cet|cest|edt|pst|pdt|eet|ist|eastern time|pacific time|heure de paris|heure locale de)\b|ملغى|الغاء|مؤجل|تاجيل/iu.test(evidence)) return null;
  const days = dates(evidence, receivedAt);
  if (days.size !== 1) return null;
  const day = [...days][0];
  const offsets = new Set();
  const text = evidence.replace(/\b(?:utc|gmt)(?:\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?)?(?![\d:])/gu, (_, sign, h, m) => {
    const offset = Number(h || 0) * 60 + Number(m || 0);
    if (offset > 14 * 60 || Number(m || 0) > 59) throw Error('Invalid UTC offset.');
    offsets.add(sign === '-' ? -offset : offset);
    return ' ';
  });
  const hours = new Set();
  let previousEnd = null;
  for (const match of text.matchAll(CLOCK)) {
    const isRangeEnd = previousEnd !== null && /^\s*(?:-|–|—|a|to)\s*$/u.test(text.slice(previousEnd, match.index));
    previousEnd = match.index + match[0].length;
    if (isRangeEnd) continue;
    const [, amHour, amMin, am, h, hm, cm, word] = match;
    const hour = word ? (['midi', 'noon'].includes(word) ? 12 : 0) : am ? Number(amHour) % 12 + (am === 'p' ? 12 : 0) : Number(h);
    const minute = Number(amMin || hm || cm || 0);
    if (hour > 23 || minute > 59 || (am && !(+amHour >= 1 && +amHour <= 12))) return null;
    hours.add(`${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`);
  }
  if (offsets.size > 1 || hours.size > 1 || (!hours.size && kind === 'meeting')) return null;
  const dayOnly = !hours.size;
  const date = `${day} ${[...hours][0] || '23:59'}`;
  const due = offsets.size && !dayOnly ? Date.parse(`${date.replace(' ', 'T')}:00Z`) - [...offsets][0] * 60000 : exactLocal(date);
  const cfg = getOffsets();
  const priorDay = new Date(Date.parse(day) - DAY).toISOString().slice(0, 10);
  const hh = String(cfg.dateOnlyHour).padStart(2, '0');
  const mm = String(cfg.dateOnlyMinute).padStart(2, '0');
  const fire = dayOnly
    ? exactLocal(`${priorDay} ${hh}:${mm}`)
    : due - (kind === 'meeting' ? cfg.meetingMinutes * 60000 : cfg.deadlineHours * 3600000);
  return { kind, due, fire, dayOnly };
}

function exactLocal(value) {
  const pattern = 'yyyy-MM-dd HH:mm';
  const result = Utilities.parseDate(value, ZONE, pattern).getTime();
  const candidates = [result - 3600000, result, result + 3600000];
  if (candidates.filter(time => Utilities.formatDate(new Date(time), ZONE, pattern) === value).length !== 1) throw Error('Ambiguous local time.');
  return result;
}

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const owner = 'owner@example.com';
const epoch = Date.parse('2026-12-16T09:00:00Z');
let now = epoch;
let currentEmail = owner;
let loseReply = false;
const sent = [];
const sentMails = [];
const triggers = [];
const props = new Map();
const mail = new Map();
const manifest = JSON.parse(fs.readFileSync(path.join(__dirname, 'appsscript.json'), 'utf8'));
assert.deepEqual(manifest.oauthScopes, [
  'https://www.googleapis.com/auth/gmail.readonly',
  'https://www.googleapis.com/auth/gmail.send',
  'https://www.googleapis.com/auth/script.scriptapp',
]);

const format = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Africa/Casablanca', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
function localDate(value, _zone, pattern) {
  const parts = Object.fromEntries(format.formatToParts(value).map(part => [part.type, part.value]));
  const day = `${parts.year}-${parts.month}-${parts.day}`;
  const time = `${parts.hour}:${parts.minute}`;
  if (pattern === 'yyyy-MM-dd') return day;
  if (pattern === 'yyyy-MM-dd HH:mm') return `${day} ${time}`;
  if (pattern === 'dd/MM/yyyy') return `${parts.day}/${parts.month}/${parts.year}`;
  return `${parts.day}/${parts.month}/${parts.year} à ${time}`;
}
function parseLocal(value, zone, pattern) {
  const expected = Date.parse(`${value.replace(' ', 'T')}:00Z`);
  let parsed = expected;
  for (let i = 0; i < 2; i++) {
    const observed = Date.parse(`${localDate(new Date(parsed), zone, pattern).replace(' ', 'T')}:00Z`);
    parsed += expected - observed;
  }
  return new Date(parsed);
}

function addMail(id, subject, body, extra = []) {
  mail.set(id, {
    internalDate: String(epoch), labelIds: ['INBOX'], payload: {
      mimeType: 'text/plain', headers: [{ name: 'Subject', value: subject }, ...extra],
      body: { data: Buffer.from(body).toString('base64url') },
    }
  });
}
addMail('seeded', 'Date limite déjà programmée', 'Date limite le 20 décembre 2026.');
addMail('resched', 'Réunion modifiable', 'Réunion le 2026-12-16 à 11h00 UTC.');
addMail('tocancel', 'Réunion annulable', 'Réunion le 2026-12-16 à 12h00 UTC.');
addMail('dedup-key', 'Sujet modifié après envoi local', 'Réunion le 2026-12-16 à 10h00 UTC.');
addMail('new', 'Nouvelle réunion', 'La réunion est prévue le 2026-12-16 à 10h00 UTC.');
const newBody = mail.get('new').payload.body;
newBody.data = Array.from(Buffer.from(newBody.data, 'base64url'));
addMail('old-send', 'Déjà notifié', 'Réunion le 2026-12-16 à 10h00 UTC.');
addMail('ambiguous', 'Réunion à vérifier', 'Réunion le 04/05/2027 à 10h00.');
addMail('echo', 'Rappel SmartNotify · Réunion', 'Réunion le 2026-12-16 à 10h00 UTC.', [{ name: 'X-SmartNotify-Reminder', value: '1' }]);
addMail('echo-subject', 'Rappel SmartNotify · Date limite', 'Date limite le 2026-12-18 à 10h00 UTC.');
addMail('ar-meeting', 'اجتماع', 'اجتماع بعد غد 10:00 UTC');
addMail('ar-cancel', 'اجتماع', 'اجتماع ملغى يوم 2026-12-18 10:00 UTC');

// Simulate a notice already sent locally with X-SmartNotify-Delivery-Key (subject-independent dedup).
sentMails.push({
  id: 'local-sent-1',
  payload: {
    mimeType: 'text/plain',
    headers: [
      { name: 'X-SmartNotify-Reminder', value: '1' },
      { name: 'X-SmartNotify-Delivery-Key', value: 'sid-dedup:v1' },
    ],
    body: { data: Buffer.from('Ancien sujet différent').toString('base64url') },
  },
});

const setup = {
  marker: 'TEST123',
  account: owner,
  exportedAt: epoch,
  offsets: { meetingMinutes: 30, deadlineHours: 24, dateOnlyHour: 9, dateOnlyMinute: 0 },
  reminders: [
    { kind: 'deadline', id: 'seeded', stableId: 'sid-seeded', version: 1, deliveryKey: 'sid-seeded:v1', due: epoch + 60 * 60000, fire: epoch + 5 * 60000, dayOnly: true, status: 'scheduled', at: epoch },
    { kind: 'meeting', id: 'resched', stableId: 'sid-resched', version: 1, deliveryKey: 'sid-resched:v1', due: epoch + 120 * 60000, fire: epoch + 90 * 60000, dayOnly: false, status: 'scheduled', at: epoch },
    { kind: 'meeting', id: 'tocancel', stableId: 'sid-tocancel', version: 1, deliveryKey: 'sid-tocancel:v1', due: epoch + 180 * 60000, fire: epoch + 150 * 60000, dayOnly: false, status: 'scheduled', at: epoch },
    { kind: 'meeting', id: 'dedup-key', stableId: 'sid-dedup', version: 1, deliveryKey: 'sid-dedup:v1', due: epoch + 60 * 60000, fire: epoch + 5 * 60000, dayOnly: false, status: 'scheduled', at: epoch },
    { kind: 'meeting', id: 'old-send', stableId: 'sid-old', version: 1, deliveryKey: 'sid-old:v1', status: 'ignored', at: epoch },
  ],
};
const context = vm.createContext({
  Date: class extends Date { static now() { return now; } }, console: { info() { }, warn() { } },
  LockService: { getScriptLock: () => ({ tryLock: () => true, releaseLock() { } }) },
  PropertiesService: {
    getScriptProperties: () => ({
      getProperty: key => props.get(key), setProperty: (key, value) => props.set(key, value),
      getProperties: () => Object.fromEntries(props), setProperties: entries => Object.entries(entries).forEach(([key, value]) => props.set(key, value)),
      deleteProperty: key => props.delete(key),
    })
  },
  ScriptApp: {
    getProjectTriggers: () => [...triggers], deleteTrigger: trigger => triggers.splice(triggers.indexOf(trigger), 1),
    newTrigger: name => ({
      timeBased: () => ({
        everyMinutes: minutes => ({
          create() {
            assert.equal(minutes, 5);
            triggers.push({ getHandlerFunction: () => name });
          }
        })
      })
    }),
  },
  Gmail: {
    Users: {
      getProfile: () => ({ emailAddress: currentEmail }),
      Messages: {
        list: (_user, options) => ({
          messages: options.q.startsWith('in:sent')
            ? sentMails.map(m => ({ id: m.id }))
            : Array.from(mail.keys(), id => ({ id })),
        }),
        get: (_user, id) => mail.get(id) || sentMails.find(m => m.id === id),
        send: ({ raw }) => {
          const eml = Buffer.from(raw, 'base64url').toString('utf8');
          assert.match(eml, /^To: owner@example\.com$/m);
          assert.match(eml, /X-SmartNotify-Reminder: 1/u);
          sent.push(eml);
          if (loseReply) throw new Error('Réponse Gmail perdue');
        },
      },
    }
  },
  Utilities: {
    Charset: { UTF_8: 'UTF-8' }, base64Encode: text => Buffer.from(text).toString('base64'),
    base64EncodeWebSafe: text => Buffer.from(text).toString('base64url'),
    base64DecodeWebSafe: text => Buffer.from(text, 'base64url'),
    newBlob: data => ({ getDataAsString: () => Buffer.from(data).toString('utf8') }),
    formatDate: localDate, parseDate: parseLocal,
  },
});

const script = fs.readFileSync(path.join(__dirname, 'Code.gs'), 'utf8')
  .replace('const SETUP = null;', `const SETUP = ${JSON.stringify(setup)};`);
vm.runInContext(script, context);
const run = expression => vm.runInContext(expression, context);

// 1. Account mismatch rejected
currentEmail = 'different@example.com';
assert.throws(() => run('installerRappelsSmartNotify()'), /compte Gmail déjà associé/);

// 2. Idempotent installation & activation notice
currentEmail = owner;
run('installerRappelsSmartNotify()');
run('installerRappelsSmartNotify()');
assert.equal(triggers.length, 1);
assert.equal(sent.length, 1);

// 3. Scan inbox: new meeting, Arabic relative meeting, ignore ambiguous/echo/Arabic cancelled
run('traiterRappelsSmartNotify()');
assert.equal(JSON.parse(props.get('r:new:meeting')).due, Date.parse('2026-12-16T10:00:00Z'));
assert.equal(JSON.parse(props.get('r:ar-meeting:meeting')).due, Date.parse('2026-12-18T10:00:00Z'));
assert.equal(props.has('r:ar-cancel:meeting'), false);
assert.equal(props.has('r:ambiguous:meeting'), false);
assert.equal(props.has('r:echo:meeting'), false);
assert.equal(props.has('r:echo-subject:deadline'), false);
assert.equal(JSON.parse(props.get('r:old-send:meeting')).status, 'ignored');

// 4. Modify after transfer (v2) + Cancel after transfer (v2 tombstone) + Stale version replay (v1)
const newDue = epoch + 240 * 60000;
const newFire = epoch + 210 * 60000;
const acks = run(`reconcileMutations(${JSON.stringify([
  { id: 'resched', stableId: 'sid-resched', kind: 'meeting', version: 2, operation: 'upsert', due: newDue, fire: newFire, dayOnly: false, deliveryKey: 'sid-resched:v2' },
  { id: 'tocancel', stableId: 'sid-tocancel', kind: 'meeting', version: 2, operation: 'cancel', tombstone: true, deliveryKey: 'sid-tocancel:v2' },
  { id: 'resched', stableId: 'sid-resched', kind: 'meeting', version: 1, operation: 'upsert', due: epoch + 120 * 60000, fire: epoch + 90 * 60000, dayOnly: false, deliveryKey: 'sid-resched:v1' },
])})`);
assert.equal(acks[0].applied, true);
assert.equal(acks[0].status, 'scheduled');
assert.equal(acks[1].applied, true);
assert.equal(acks[1].status, 'cancelled');
assert.equal(acks[2].applied, false);
assert.equal(acks[2].reason, 'stale_version');

// Re-running installer with older SETUP (v1) must NOT resurrect cancelled or revert v2 reschedule
run('installerRappelsSmartNotify()');
assert.equal(JSON.parse(props.get('r:resched:meeting')).version, 2);
assert.equal(JSON.parse(props.get('r:resched:meeting')).due, newDue);
assert.equal(JSON.parse(props.get('r:tocancel:meeting')).status, 'cancelled');

// 5. Handover delivery: seeded fires, dedup-key skipped via X-SmartNotify-Delivery-Key without subject match
now += 12 * 60000;
run('traiterRappelsSmartNotify()');
assert.equal(sent.length, 2);
assert.match(sent[1], /X-SmartNotify-Delivery-Key: sid-seeded:v1/u);
assert.equal(JSON.parse(props.get('r:seeded:deadline')).status, 'sent');
assert.equal(JSON.parse(props.get('r:dedup-key:meeting')).status, 'sent');

// 6. Cancel received AFTER delivery must NEVER erase 'sent'
const lateCancel = run(`reconcileMutations(${JSON.stringify([
  { id: 'seeded', stableId: 'sid-seeded', kind: 'deadline', version: 2, operation: 'cancel', tombstone: true },
])})`);
assert.equal(lateCancel[0].applied, false);
assert.equal(lateCancel[0].status, 'sent');
assert.equal(lateCancel[0].reason, 'already_delivered');
assert.equal(JSON.parse(props.get('r:seeded:deadline')).status, 'sent');

// 7. Unknown delivery outcome: never blindly re-sent
now += 20 * 60000;
loseReply = true;
run('traiterRappelsSmartNotify()');
run('traiterRappelsSmartNotify()');
assert.equal(sent.length, 3);
assert.equal(JSON.parse(props.get('r:new:meeting')).status, 'unknown');
loseReply = false;

// 8. At old fire time (+90m) and cancelled fire time (+150m): ZERO send
now = epoch + 100 * 60000;
run('traiterRappelsSmartNotify()');
assert.equal(sent.length, 3);
now = epoch + 160 * 60000;
run('traiterRappelsSmartNotify()');
assert.equal(sent.length, 3);

// 9. At NEW rescheduled fire time (+210m): EXACTLY ONE send with v2 delivery key
now = epoch + 215 * 60000;
run('traiterRappelsSmartNotify()');
assert.equal(sent.length, 4);
assert.match(sent[3], /X-SmartNotify-Delivery-Key: sid-resched:v2/u);
assert.equal(JSON.parse(props.get('r:resched:meeting')).status, 'sent');

// 10. Pause removes trigger
run('mettreRappelsSmartNotifyEnPause()');
assert.equal(triggers.length, 0);
console.log('Rappels cloud : transfert, réconciliation versionnée, annulation, déduplication, dates et arrêt vérifiés avec Gmail simulé.');

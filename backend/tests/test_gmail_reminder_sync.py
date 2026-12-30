"""Tests de fiabilisation et parité Python/Node pour les rappels Gmail cloud (simulés)."""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import HistoryDatabase, upgrade_database
from app.gmail_history import GmailAccount, connect_account
from app.gmail_mobile_reminders import deliver_due, mobile_enabled, set_mobile_delivery
from app.gmail_oauth import DesktopClient, OAuthTokens
from app.gmail_reminder_sync import (
    SimulatedCloudTransport,
    begin_handover_to_cloud,
    begin_handover_to_local,
    confirm_cloud_active,
    confirm_local_active,
    get_authority,
    reconcile_outbox,
    stable_reminder_id,
    suspend_authority,
)
from app.gmail_reminders import change_reminder, scan_gmail
from app.history import Conflict, HistoryRepository
from app.history_auth import create_user
from app.history_schemas import MessageCreate
from app.main import create_app
from app.models import GmailSyncState, Reminder, ReminderSyncOutbox, Task
from app.reminder_dates import (
    LOCAL_ZONE,
    ReminderOffsets,
    alert_at,
    detect,
    exact_local,
)
from scripts.prepare_gmail_cloud import reminders_for_cloud

FROZEN_NOW = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
PASSWORD = "local-sync-test-password"
REPO_ROOT = Path(__file__).resolve().parents[2]
CLOUD_SCRIPT = REPO_ROOT / "cloud" / "gmail_reminders" / "Code.gs"


def _setup_gmail_owner(tmp_path: Path):
    db = HistoryDatabase(tmp_path / "sync.sqlite3", Fernet.generate_key().decode())
    upgrade_database(db)
    owner = create_user(db, "sync-owner", PASSWORD)
    account = GmailAccount(
        "owner@example.com",
        DesktopClient("test.apps.googleusercontent.com", "test"),
        OAuthTokens("access-tok", "refresh-tok", 2**31 - 1),
    )
    source = connect_account(db, owner, account)
    with db.sessions.begin() as s:
        state = s.scalar(
            select(GmailSyncState).where(GmailSyncState.source_id == source)
        )
        state.send_oauth_ciphertext = account.seal(db)
    return db, owner, source


def test_stable_id_is_independent_of_subject_and_single_deliverer_is_enforced(
    tmp_path, monkeypatch
):
    monkeypatch.setattr("app.gmail_reminders.utcnow", lambda: FROZEN_NOW)
    monkeypatch.setattr("app.gmail_mobile_reminders.utcnow", lambda: FROZEN_NOW)
    db, owner, source = _setup_gmail_owner(tmp_path)
    try:
        sid_a = stable_reminder_id(owner, source, "msg-42", "meeting", 1)
        sid_b = stable_reminder_id(owner, source, "msg-42", "meeting", 1)
        sid_other = stable_reminder_id(owner, source, "msg-42", "deadline", 1)
        assert sid_a == sid_b and sid_a != sid_other

        repo = HistoryRepository(db, owner)
        repo.add_message(
            MessageCreate(
                source_id=source,
                remote_id="msg-42",
                subject="Sujet initial",
                content="Réunion le 2026-12-16 à 09h20 UTC.",
                received_at=FROZEN_NOW,
            )
        )
        assert scan_gmail(db, owner) == {"scheduled": 1}
        with db.sessions() as s:
            rem = s.scalar(select(Reminder))
            assert rem.stable_id == sid_a
            assert rem.version == 1
            assert rem.delivery_key == f"{sid_a}:v1"

        # Enable local mobile delivery while authority == local
        set_mobile_delivery(db, owner, True)
        assert mobile_enabled(db, owner)

        # Start handover to cloud -> local delivery is IMMEDIATELY disabled (zero overlap window)
        begin_handover_to_cloud(db, owner, source, sync_channel_ready=False)
        assert not mobile_enabled(db, owner)
        assert get_authority(db, owner).authority == "handover_to_cloud"

        # Cannot re-enable local delivery during handover or cloud or suspended
        with pytest.raises(Conflict):
            set_mobile_delivery(db, owner, True)

        sends = []
        with httpx.Client(
            transport=httpx.MockTransport(
                lambda req: (sends.append(req), httpx.Response(200, json={"id": "x"}))[1]
            )
        ) as http:
            assert not deliver_due(db, owner, http)
            confirm_cloud_active(db, owner, source, sync_channel_ready=False)
            assert not deliver_due(db, owner, http)
            suspend_authority(db, owner, "Résultat incertain")
            assert not deliver_due(db, owner, http)
        assert sends == []

        # Transition back to local after verified pause
        begin_handover_to_local(db, owner, source)
        assert get_authority(db, owner).authority == "handover_to_local"
        confirm_local_active(db, owner)
        assert get_authority(db, owner).authority == "local"
    finally:
        db.engine.dispose()


def test_unsynchronizable_local_edits_blocked_when_cloud_active_without_channel(
    tmp_path, monkeypatch
):
    monkeypatch.setattr("app.gmail_reminders.utcnow", lambda: FROZEN_NOW)
    db, owner, source = _setup_gmail_owner(tmp_path)
    try:
        repo = HistoryRepository(db, owner)
        repo.add_message(
            MessageCreate(
                source_id=source,
                remote_id="msg-lock",
                subject="Réunion",
                content="Réunion le 2026-12-16 à 15h00 UTC.",
                received_at=FROZEN_NOW,
            )
        )
        scan_gmail(db, owner)
        with db.sessions() as s:
            task_id = s.scalar(select(Task.id))

        begin_handover_to_cloud(db, owner, source, sync_channel_ready=False)
        confirm_cloud_active(db, owner, source, sync_channel_ready=False)

        with pytest.raises(Conflict, match="sans canal de synchronisation vérifié"):
            change_reminder(
                repo, task_id, "scheduled", datetime(2026, 12, 17, 16, 0)
            )
        with pytest.raises(Conflict, match="sans canal de synchronisation vérifié"):
            change_reminder(repo, task_id, "cancel")
    finally:
        db.engine.dispose()


def test_outbox_sync_ack_timeout_replay_concurrency_and_cancel_after_delivery(
    tmp_path, monkeypatch
):
    monkeypatch.setattr("app.gmail_reminders.utcnow", lambda: FROZEN_NOW)
    db, owner, source = _setup_gmail_owner(tmp_path)
    try:
        repo = HistoryRepository(db, owner)
        repo.add_message(
            MessageCreate(
                source_id=source,
                remote_id="msg-sync",
                subject="Entretien",
                content="Entretien le 2026-12-16 à 14h00 UTC.",
                received_at=FROZEN_NOW,
            )
        )
        scan_gmail(db, owner)
        with db.sessions() as s:
            task_id = s.scalar(select(Task.id))

        # Activate cloud WITH verified simulated sync channel
        begin_handover_to_cloud(db, owner, source, sync_channel_ready=True)
        confirm_cloud_active(db, owner, source, sync_channel_ready=True)
        transport = SimulatedCloudTransport()

        # Concurrent edit mismatch rejected
        with pytest.raises(Conflict, match="modifié entre-temps"):
            change_reminder(
                repo,
                task_id,
                "scheduled",
                datetime(2026, 12, 17, 11, 0),
                expected_version=99,
            )

        # Modify date -> version becomes 2, sync_state MUST be pending_sync (NOT synced before ACK)
        edited = change_reminder(
            repo,
            task_id,
            "scheduled",
            datetime(2026, 12, 17, 11, 0),
            expected_version=1,
        )
        assert edited.version == 2
        assert edited.sync_state == "pending_sync"
        assert edited.synced_version == 0

        # Fault 1: timeout BEFORE ACK -> stays sync_unknown, NOT synced
        transport.fault = "timeout_before_ack"
        assert reconcile_outbox(db, owner, transport, now_fn=lambda: FROZEN_NOW) == {
            "unknown": 1
        }
        with db.sessions() as s:
            rem = s.scalar(select(Reminder))
            assert rem.sync_state == "sync_unknown"
            assert rem.synced_version == 0

        # Fault 2: timeout AFTER ACK (applied in cloud, reply lost) -> still sync_unknown locally
        transport.fault = "timeout_after_ack"
        later = FROZEN_NOW + timedelta(minutes=10)
        assert reconcile_outbox(db, owner, transport, now_fn=lambda: later) == {
            "unknown": 1
        }
        assert transport.records[edited.stable_id]["version"] == 2

        # Replay after recovery -> idempotent ACK marks synced!
        transport.fault = "none"
        even_later = later + timedelta(minutes=15)
        assert reconcile_outbox(db, owner, transport, now_fn=lambda: even_later) == {
            "acked": 1
        }
        with db.sessions() as s:
            rem = s.scalar(select(Reminder))
            assert rem.sync_state == "synced"
            assert rem.synced_version == 2
            assert rem.cloud_state == "scheduled"

        # Simulate cloud already delivered the reminder before a late local cancel arrives
        transport.records[edited.stable_id]["status"] = "sent"
        cancelled = change_reminder(repo, task_id, "cancel")
        assert cancelled.state == "cancelled"
        assert cancelled.version == 3
        assert cancelled.sync_state == "pending_sync"

        res = reconcile_outbox(db, owner, transport, now_fn=lambda: even_later)
        assert res == {"already_delivered": 1}
        with db.sessions() as s:
            rem = s.scalar(select(Reminder))
            assert rem.cloud_state == "sent"  # Delivered status preserved!
            assert rem.sync_state == "synced"
            assert rem.synced_version == 3
    finally:
        db.engine.dispose()


def test_edit_locked_on_unknown_delivery_and_self_reminder_loop_blocked(
    tmp_path, monkeypatch
):
    monkeypatch.setattr("app.gmail_reminders.utcnow", lambda: FROZEN_NOW)
    db, owner, source = _setup_gmail_owner(tmp_path)
    try:
        repo = HistoryRepository(db, owner)
        # Self-reminder email must NOT generate a recursive reminder
        repo.add_message(
            MessageCreate(
                source_id=source,
                remote_id="self-loop",
                subject="Rappel SmartNotify · Réunion",
                content="Réunion prévue le 2026-12-17 à 10h00 UTC.",
                received_at=FROZEN_NOW,
            )
        )
        repo.add_message(
            MessageCreate(
                source_id=source,
                remote_id="real-mail",
                subject="Point projet",
                content="Réunion le 2026-12-17 à 10h00 UTC.",
                received_at=FROZEN_NOW,
            )
        )
        assert scan_gmail(db, owner) == {"scheduled": 1}
        with db.sessions.begin() as s:
            rem = s.scalar(select(Reminder))
            task_id = rem.task_id
            rem.mobile_state = "unknown"

        with pytest.raises(Conflict, match="verrouillée"):
            change_reminder(
                repo, task_id, "scheduled", datetime(2026, 12, 18, 10, 0)
            )
    finally:
        db.engine.dispose()


def test_date_parity_ramadan_dst_offsets_and_api_visibility(tmp_path, monkeypatch):
    monkeypatch.setattr("app.gmail_reminders.utcnow", lambda: FROZEN_NOW)
    # Non-existent spring-forward hour in Africa/Casablanca (after Ramadan 2026: 2026-03-22 02:30)
    with pytest.raises(ValueError, match="changement de fuseau"):
        exact_local(datetime(2026, 3, 22, 2, 30), LOCAL_ZONE)
    # Ambiguous fall-back hour in Africa/Casablanca (start of Ramadan 2026: 2026-02-15 02:30)
    with pytest.raises(ValueError, match="changement de fuseau"):
        exact_local(datetime(2026, 2, 15, 2, 30), LOCAL_ZONE)

    # Arabic relative & cancellation parity
    ar_ok = detect("اجتماع", "اجتماع بعد غد 10:00 UTC", FROZEN_NOW)
    assert len(ar_ok) == 1 and ar_ok[0].due_at == datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    ar_cancel = detect("اجتماع", "اجتماع ملغى يوم 2026-12-18 10:00 UTC", FROZEN_NOW)
    assert len(ar_cancel) == 1 and ar_cancel[0].due_at is None

    # Custom offsets via ReminderOffsets
    due = datetime(2026, 12, 18, 14, 0, tzinfo=UTC)
    custom = ReminderOffsets(meeting_minutes=45, deadline_hours=12, date_only_hour=8, date_only_minute=30)
    assert alert_at(due, "meeting", False, FROZEN_NOW, offsets=custom) == due - timedelta(minutes=45)
    assert alert_at(due, "deadline", False, FROZEN_NOW, offsets=custom) == due - timedelta(hours=12)

    # API authority & offsets visibility
    db, _owner, _source = _setup_gmail_owner(tmp_path)
    try:
        with TestClient(create_app(history_database=db)) as client:
            token = client.post(
                "/api/v1/auth/login",
                json={"username": "sync-owner", "password": PASSWORD},
            ).json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}
            auth = client.get("/api/v1/gmail-reminders/authority", headers=headers).json()
            assert auth["authority"] == "local" and auth["pending_outbox"] == 0

            updated_offsets = client.patch(
                "/api/v1/gmail-reminders/offsets",
                headers=headers,
                json={
                    "meeting_minutes": 45,
                    "deadline_hours": 12,
                    "date_only_hour": 8,
                    "date_only_minute": 30,
                },
            )
            assert updated_offsets.status_code == 200
            assert updated_offsets.json()["meeting_minutes"] == 45
            assert (
                client.get("/api/v1/gmail-reminders/offsets", headers=headers).json()[
                    "date_only_minute"
                ]
                == 30
            )
    finally:
        db.engine.dispose()


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js non disponible")
def test_cross_python_node_modify_cancel_and_date_parity_on_frozen_clock(
    tmp_path, monkeypatch
):
    """Scénario complet Python -> Apps Script (Node) sur horloge figée :
    1. Modifier après transfert puis arrêter le PC -> 1 seul rappel au nouvel horaire.
    2. Annuler après transfert puis arrêter le PC -> 0 rappel.
    3. Parité de détection de dates FR/EN/AR entre Python et Apps Script.
    """
    monkeypatch.setattr("app.gmail_reminders.utcnow", lambda: FROZEN_NOW)
    monkeypatch.setattr("scripts.prepare_gmail_cloud.utcnow", lambda: FROZEN_NOW)
    db, owner, source = _setup_gmail_owner(tmp_path)
    try:
        repo = HistoryRepository(db, owner)
        repo.add_message(
            MessageCreate(
                source_id=source,
                remote_id="m-modify",
                subject="Entretien technique",
                content="Réunion le 2026-12-16 à 11h00 UTC.",
                received_at=FROZEN_NOW,
            )
        )
        repo.add_message(
            MessageCreate(
                source_id=source,
                remote_id="m-cancel",
                subject="Point hebdo",
                content="Réunion le 2026-12-16 à 12h00 UTC.",
                received_at=FROZEN_NOW,
            )
        )
        assert scan_gmail(db, owner) == {"scheduled": 2}

        # Export initial snapshot (v1) to cloud
        initial_export = reminders_for_cloud(db, owner, source)
        begin_handover_to_cloud(db, owner, source, sync_channel_ready=True)
        confirm_cloud_active(db, owner, source, sync_channel_ready=True)

        # After transfer: modify m-modify to 15:00 Casablanca (14:00 UTC), cancel m-cancel
        with db.sessions() as s:
            rows = s.execute(
                select(Task.id, Reminder.stable_id, Reminder.task_id)
                .join(Reminder, Reminder.task_id == Task.id)
            ).all()
        by_sid = {sid: tid for tid, sid, _ in rows}
        sid_mod = stable_reminder_id(owner, source, "m-modify", "meeting")
        sid_can = stable_reminder_id(owner, source, "m-cancel", "meeting")

        change_reminder(
            repo, by_sid[sid_mod], "scheduled", datetime(2026, 12, 16, 15, 0)
        )
        change_reminder(repo, by_sid[sid_can], "cancel")

        # Extract encrypted outbox payloads generated by Python
        with db.sessions() as s:
            mutations = [
                json.loads(db.decrypt(entry.payload_ciphertext))
                for entry in s.scalars(
                    select(ReminderSyncOutbox).order_by(
                        ReminderSyncOutbox.stable_id, ReminderSyncOutbox.version
                    )
                ).all()
            ]
        assert len(mutations) == 2

        # Shared date parity fixtures (Python results: local wall-clock in Africa/Casablanca + UTC for explicit UTC)
        parity_cases = [
            ("Réunion FR", "Réunion le 2026-12-18 à 14h30 UTC.", True),
            ("Deadline EN", "Deadline on December 20, 2026.", False),
            ("Meeting AR", "اجتماع غدا 10:00 UTC", True),
            ("Ambiguous", "Réunion le 05/06/2027 à 10h00.", False),
        ]
        py_dates = {}
        for name, body, explicit_utc in parity_cases:
            res = detect(name, body, FROZEN_NOW)
            if not res or not res[0].due_at:
                py_dates[name] = None
            elif explicit_utc:
                py_dates[name] = int(res[0].due_at.timestamp() * 1000)
            else:
                py_dates[name] = res[0].due_at.astimezone(LOCAL_ZONE).strftime(
                    "%Y-%m-%d %H:%M"
                )

        # Run Node harness executing real cloud/gmail_reminders/Code.gs on frozen clock
        harness = f"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const epoch = {int(FROZEN_NOW.timestamp() * 1000)};
let now = epoch;
const props = new Map();
const sent = [];
const triggers = [];
const mail = new Map([
  ['m-modify', {{ payload: {{ headers: [{{ name: 'Subject', value: 'Entretien technique' }}] }} }}],
  ['m-cancel', {{ payload: {{ headers: [{{ name: 'Subject', value: 'Point hebdo' }}] }} }}],
]);

const format = new Intl.DateTimeFormat('en-CA', {{
  timeZone: 'Africa/Casablanca', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
}});
function localDate(value, _zone, pattern) {{
  const parts = Object.fromEntries(format.formatToParts(value).map(p => [p.type, p.value]));
  const day = `${{parts.year}}-${{parts.month}}-${{parts.day}}`;
  const time = `${{parts.hour}}:${{parts.minute}}`;
  if (pattern === 'yyyy-MM-dd') return day;
  if (pattern === 'yyyy-MM-dd HH:mm') return `${{day}} ${{time}}`;
  if (pattern === 'dd/MM/yyyy') return `${{parts.day}}/${{parts.month}}/${{parts.year}}`;
  return `${{parts.day}}/${{parts.month}}/${{parts.year}} à ${{time}}`;
}}
function parseLocal(value, zone, pattern) {{
  const expected = Date.parse(`${{value.replace(' ', 'T')}}:00Z`);
  let parsed = expected;
  for (let i = 0; i < 2; i++) {{
    const observed = Date.parse(`${{localDate(new Date(parsed), zone, pattern).replace(' ', 'T')}}:00Z`);
    parsed += expected - observed;
  }}
  return new Date(parsed);
}}

const setup = {{
  marker: 'CROSS01',
  account: 'owner@example.com',
  exportedAt: epoch,
  reminders: {json.dumps(initial_export)},
}};
const ctx = vm.createContext({{
  Date: class extends Date {{ static now() {{ return now; }} }},
  console: {{ info() {{}}, warn() {{}} }},
  LockService: {{ getScriptLock: () => ({{ tryLock: () => true, releaseLock() {{}} }}) }},
  PropertiesService: {{ getScriptProperties: () => ({{
    getProperty: k => props.get(k), setProperty: (k, v) => props.set(k, v),
    getProperties: () => Object.fromEntries(props),
    setProperties: e => Object.entries(e).forEach(([k, v]) => props.set(k, v)),
    deleteProperty: k => props.delete(k),
  }}) }},
  ScriptApp: {{
    getProjectTriggers: () => [...triggers],
    deleteTrigger: t => triggers.splice(triggers.indexOf(t), 1),
    newTrigger: n => ({{ timeBased: () => ({{ everyMinutes: () => ({{ create() {{ triggers.push({{ getHandlerFunction: () => n }}); }} }}) }}) }}),
  }},
  Gmail: {{ Users: {{
    getProfile: () => ({{ emailAddress: 'owner@example.com' }}),
    Messages: {{
      list: () => ({{ messages: [] }}),
      get: (_u, id) => mail.get(id),
      send: ({{ raw }}) => sent.push(Buffer.from(raw, 'base64url').toString('utf8')),
    }},
  }} }},
  Utilities: {{
    Charset: {{ UTF_8: 'UTF-8' }},
    base64Encode: t => Buffer.from(t).toString('base64'),
    base64EncodeWebSafe: t => Buffer.from(t).toString('base64url'),
    base64DecodeWebSafe: t => Buffer.from(t, 'base64url'),
    newBlob: d => ({{ getDataAsString: () => Buffer.from(d).toString('utf8') }}),
    formatDate: localDate, parseDate: parseLocal,
  }},
}});
const code = fs.readFileSync({json.dumps(str(CLOUD_SCRIPT))}, 'utf8')
  .replace('const SETUP = null;', 'const SETUP = ' + JSON.stringify(setup) + ';');
vm.runInContext(code, ctx);
const run = expr => vm.runInContext(expr, ctx);

// 1. Install initial export -> activation notice (1 mail)
run('installerRappelsSmartNotify()');
assert.equal(sent.length, 1);

// 2. Apply Python outbox mutations (reschedule + cancel) -> ACKed; PC now "OFF"
const mutations = {json.dumps(mutations)};
const acks = run('reconcileMutations(' + JSON.stringify(mutations) + ')');
assert.equal(acks.length, 2);
assert.equal(acks.every(a => a.applied === true), true);

// 3. Old fire times (10:35 UTC for m-modify v1, 11:35 UTC for m-cancel v1): ZERO sent!
now = Date.parse('2026-12-16T10:35:00Z');
run('traiterRappelsSmartNotify()');
now = Date.parse('2026-12-16T11:35:00Z');
run('traiterRappelsSmartNotify()');
assert.equal(sent.length, 1);

// 4. New fire time (5 min after rescheduled fire_at): EXACTLY ONE sent!
const modMutation = mutations.find(m => m.id === 'm-modify');
now = modMutation.fire + 5 * 60000;
run('traiterRappelsSmartNotify()');
assert.equal(sent.length, 2, 'props=' + JSON.stringify([...props]) + ' acks=' + JSON.stringify(acks));
assert.match(sent[1], /X-SmartNotify-Delivery-Key: {sid_mod}:v2/);

// 5. Parity check on dates (exact UTC for explicit UTC, local Casablanca wall-clock for local dates)
const cases = {json.dumps(parity_cases)};
const expected = {json.dumps(py_dates)};
for (const [name, body, explicitUtc] of cases) {{
  const found = run('detect(' + JSON.stringify(name) + ', ' + JSON.stringify(body) + ', ' + epoch + ')');
  const got = !found.length ? null : explicitUtc ? found[0].due : localDate(new Date(found[0].due), 'Africa/Casablanca', 'yyyy-MM-dd HH:mm');
  assert.equal(got, expected[name], 'Mismatch on ' + name);
}}
console.log('CROSS_PARITY_OK');
"""
        proc = subprocess.run(
            ["node", "-e", harness],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr + "\n" + proc.stdout
        assert "CROSS_PARITY_OK" in proc.stdout
    finally:
        db.engine.dispose()

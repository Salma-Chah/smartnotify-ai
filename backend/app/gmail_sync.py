"""Gmail full and incremental synchronization over durable SQLite checkpoints."""

from dataclasses import dataclass, replace
from datetime import UTC
from time import time

import httpx

from app.gmail import GmailClient, history_id, identifier, normalize_message
from app.gmail_history import GmailAccount, GmailStore
from app.gmail_oauth import GmailAuthRequired, GmailError
from app.models import utcnow

INITIAL_DAYS = 14
PAGE_SIZE = 50
SECONDS_PER_DAY = 86400


@dataclass(frozen=True)
class SyncResult:
    imported: int = 0
    more_pending: bool = False
    busy: bool = False


def page_token(payload: dict) -> str | None:
    token = payload.get("nextPageToken")
    if token is not None and (
        not isinstance(token, str) or not 1 <= len(token) <= 2048
    ):
        raise GmailError("Jeton de pagination Gmail invalide.")
    return token


def incremental_ids(payload: dict):
    unique = {}
    for event in payload.get("history", []):
        for change in event.get("messagesAdded", []):
            unique[identifier(change["message"].get("id"))] = None
        for change in event.get("labelsAdded", []):
            if "INBOX" in change.get("labelIds", []):
                unique[identifier(change["message"].get("id"))] = None
    return unique


def sync_once(
    store: GmailStore, http: httpx.Client, *, max_pages: int = 5
) -> SyncResult:
    if max_pages < 1:
        raise ValueError("Le nombre de pages doit être positif.")
    claimed = store.claim()
    if claimed is None:
        return SyncResult(busy=True)
    lease, state = claimed
    try:
        account = GmailAccount.unseal(store.db, state.oauth_ciphertext)

        def persist_tokens(tokens):
            store.progress(
                lease, oauth_ciphertext=replace(account, tokens=tokens).seal(store.db)
            )

        client = GmailClient(
            http, account.config, account.tokens, on_refresh=persist_tokens
        )
        cursor, full_anchor, since, token = (
            state.cursor,
            state.full_cursor,
            state.full_since,
            state.page_token,
        )
        imported = 0
        reset_page = False
        for _ in range(max_pages):
            store.progress(lease)
            if cursor is None and full_anchor is None:
                address, full_anchor = client.profile()
                if address != account.email:
                    raise GmailAuthRequired(
                        "Le compte Gmail actif ne correspond plus au compte associé."
                    )
                since = int(time()) - INITIAL_DAYS * SECONDS_PER_DAY
                if state.last_synced_at is not None:
                    last_sync = state.last_synced_at.replace(tzinfo=UTC)
                    since = min(since, int(last_sync.timestamp()) - SECONDS_PER_DAY)
                store.progress(
                    lease, full_cursor=full_anchor, full_since=since, page_token=None
                )

            params = [("maxResults", str(PAGE_SIZE))]
            if token is not None:
                params.append(("pageToken", token))
            try:
                if cursor is None:
                    response = client.get(
                        "messages",
                        params=params
                        + [("labelIds", "INBOX"), ("q", f"after:{since}")],
                    )
                    ids = dict.fromkeys(
                        identifier(item.get("id"))
                        for item in response.get("messages", [])
                    )
                else:
                    response = client.get(
                        "history",
                        params=params
                        + [
                            ("startHistoryId", cursor),
                            ("labelId", "INBOX"),
                            ("historyTypes", "messageAdded"),
                            ("historyTypes", "labelAdded"),
                        ],
                    )
                    ids = incremental_ids(response)
            except GmailError as error:
                if error.status == 404 and cursor is not None:
                    cursor = full_anchor = token = None
                    store.progress(
                        lease,
                        cursor=None,
                        full_cursor=None,
                        full_since=None,
                        page_token=None,
                    )
                    continue
                if error.status == 400 and token is not None and not reset_page:
                    token, reset_page = None, True
                    store.progress(lease, page_token=None)
                    continue
                raise

            for remote_id in ids:
                store.progress(lease)
                try:
                    raw = client.message(remote_id)
                except GmailError as error:
                    if error.status == 404:
                        continue
                    raise
                mail = normalize_message(raw, account.email)
                if mail is not None:
                    imported += store.save_mail(lease, mail)

            next_page = page_token(response)
            if next_page is not None:
                if next_page == token:
                    raise GmailError("Gmail a retourné une page déjà traitée.")
                token = next_page
                store.progress(lease, page_token=token)
                continue
            new_cursor = (
                full_anchor if cursor is None else history_id(response.get("historyId"))
            )
            store.progress(
                lease,
                cursor=new_cursor,
                full_cursor=None,
                full_since=None,
                page_token=None,
                last_synced_at=utcnow(),
            )
            return SyncResult(imported)
        return SyncResult(imported, more_pending=True)
    finally:
        store.release(lease)

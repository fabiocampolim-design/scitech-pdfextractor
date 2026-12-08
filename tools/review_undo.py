# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Inverse changes for a run's reviewer decisions. Audit events are append-only."""

import copy


def _fields(state):
    """Address excerpts by stable ID, independent of their section or deletion."""
    sections = state["sections"]
    deleted = state.get("deleted_items", [])
    items = {i["id"]: i for s in sections for i in s["items"]}
    items.update((e["item"]["id"], e["item"]) for e in deleted)
    return {
        "section_order": [s["id"] for s in sections],
        "sections": {s["id"]: {**s, "items": [i["id"] for i in s["items"]]} for s in sections},
        "items": items,
        "deleted_order": [e["item"]["id"] for e in deleted],
        "deleted": {e["item"]["id"]: {k: v for k, v in e.items() if k != "item"} for e in deleted},
    }


def latest(state):
    if state.get("undo_revision") == state["revision"]:
        stack = state["undo_stack"]
        return {k: stack[-1][k] for k in ("action", "section", "item")} if stack else None
    # Older versions recorded deleted excerpts but no inverses for arbitrary
    # mutations. Only offer the tombstone if the final revision proves its origin.
    history = state.get("history", [])
    deleted = state.get("deleted_items", [])
    if history and deleted:
        last = history[-1]
        if (
            last.get("action") == "delete_item"
            and last.get("revision") == state["revision"] - 1
            and last.get("item") == deleted[-1]["item"]["id"]
            and last.get("section") == deleted[-1]["section"]
        ):
            return {k: last[k] for k in ("action", "section", "item")}
    return None


def prepare(state):
    if state.get("undo_revision") != state["revision"]:
        legacy = latest(state)
        state["undo_stack"] = [legacy] if legacy else []


def checkpoint(state):
    prepare(state)
    fields = _fields(state)
    # Histories only grow. Keep their references for a removed excerpt without
    # copying every historical reading while a reviewer types a correction.
    histories = (i["history"] for i in fields["items"].values() if "history" in i)
    return copy.deepcopy(fields, {id(h): h for h in histories})


def _changes(before, after, path=()):
    """Record only replaced fields, removed objects and new keys to erase."""
    for key, old in before.items():
        if key == "history" and len(path) == 2 and path[0] == "items":
            continue
        field = (*path, key)
        if key not in after:
            yield {"path": field, "value": old}
        elif old != after[key]:
            # A validation result describes one crop. Restore it as a unit even
            # if a different result was imported between the edit and its undo.
            if key != "validation" and isinstance(old, dict) and isinstance(after[key], dict):
                yield from _changes(old, after[key], field)
            else:
                yield {"path": field, "value": old}
    for key in after.keys() - before.keys():
        yield {"path": (*path, key)}


def remember(state, before, action, section, item, **metadata):
    changes = list(_changes(before, _fields(state)))
    state["undo_stack"].append(dict(action=action, section=section, item=item, changes=changes, **metadata))


def finish_retry(state, before, batch):
    # Results belong to the initiating decision even when someone has edited
    # another section while the engine was running, or undone this very retry.
    entry = next((e for e in reversed(state["undo_stack"]) if e.get("batch") == batch), None)
    if entry:
        entry["changes"][:0] = _changes(before, _fields(state))


def revert(state, changes):
    fields = _fields(state)
    for change in changes:
        *parents, key = change["path"]
        obj = fields
        for part in parents:
            obj = obj[part]
        if "value" in change:
            obj[key] = change["value"]
        else:
            obj.pop(key, None)
    items = fields["items"]
    state["sections"] = []
    for sid in fields["section_order"]:
        section = fields["sections"][sid]
        state["sections"].append({**section, "items": [items[i] for i in section["items"]]})
    state["deleted_items"] = [{**fields["deleted"][i], "item": items[i]} for i in fields["deleted_order"]]

"""Technicians the agent can call. They are entered by the user in Settings and stored locally.

The first technician in the list is the unit's own technician: they receive every alert and are asked
first for a job. The others are asked in list order if the first one cannot come.
"""
from . import db


def all_technicians():
    return [{**t, "id": str(t["id"])} for t in db.list_technicians()]


def primary():
    people = all_technicians()
    return people[0] if people else None


def candidates(skill, exclude=()):
    return [t for t in all_technicians() if skill in (t.get("skills") or []) and t["id"] not in exclude]

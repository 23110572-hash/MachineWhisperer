"""Creates the MachineWhisperer tables in the Neon database and prints them.

    python create_tables.py

The backend also creates missing tables on start-up, so this is only needed to set up or inspect a
new database.
"""
from sqlalchemy import inspect

from app.db import engine

inspector = inspect(engine)
for table in sorted(inspector.get_table_names()):
    cols = ", ".join(f"{c['name']} {c['type']}" for c in inspector.get_columns(table))
    print(f"{table}: {cols}")

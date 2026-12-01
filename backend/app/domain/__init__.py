"""Domain layer: pure Python.

Must not import FastAPI, Pydantic, SQLAlchemy, openpyxl, lxml, pandas, RapidFuzz or any
outer layer. Enforced by import-linter (backend/.importlinter, contract "domain-purity").
"""

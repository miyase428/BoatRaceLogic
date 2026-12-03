"""Durable state writer; incomplete temporary records are never successful."""
from dashboard_files import atomic_json

def write_state(directory,name,value):
    if name!="status.json":
        raise ValueError("Invalid state filename")
    atomic_json(directory,name,value)

"""Optional MongoDB store for fetus identities and research analysis snapshots."""
import os
from functools import lru_cache

from fastapi import HTTPException


@lru_cache(maxsize=4)
def mongo_client(uri):
    from pymongo import MongoClient
    return MongoClient(uri, serverSelectionTimeoutMS=2000)


def database(required=True):
    uri = os.getenv('ECHO_FETAL_MONGO_URI')
    if not uri:
        if not required:
            return None
        raise HTTPException(503, 'Fetal longitudinal storage is not configured')
    return mongo_client(uri)[os.getenv('ECHO_FETAL_MONGO_DATABASE', 'echo_fetal')]

"""Explicit operational and transcript files for user-requested storage maintenance."""
from pathlib import Path


def operational(net):
    return list(dict.fromkeys([net.store, *(store for store,_ in net.project_stores())]))


def all_files(net):
    from . import compiler_trial_storage, project_analysis_storage
    from .transcripts import service
    operational_stores = operational(net)
    stores = list(operational_stores)
    for store,pids in net.project_stores():
        if store is not net.store and Path(str(store.path)+'.transcripts.sqlite3').is_file():
            stores.append(service(net).for_project(pids[0]).store)
    for store in operational_stores:
        for storage in (compiler_trial_storage, project_analysis_storage):
            if archive := storage.sidecar(store):
                stores.append(archive)
    return list(dict.fromkeys(stores))

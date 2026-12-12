"""Explicit operational and transcript files for user-requested storage maintenance."""
from pathlib import Path


def operational(net):
    return list(dict.fromkeys([net.store, *(store for store,_ in net.project_stores())]))


def all_files(net):
    from .compiler_trial_storage import sidecar
    from .transcripts import service
    operational_stores = operational(net)
    stores = list(operational_stores)
    for store,pids in net.project_stores():
        if store is not net.store and Path(str(store.path)+'.transcripts.sqlite3').is_file():
            stores.append(service(net).for_project(pids[0]).store)
    stores.extend(archive for store in operational_stores if (archive := sidecar(store)))
    return list(dict.fromkeys(stores))

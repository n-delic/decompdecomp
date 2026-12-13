"""The inspector's saved before/after C; historical C is never a new matching verdict."""


def detail(store, fn, *, history=True):
    polished = fn['status'] == 'matched' and bool(fn['readable'])
    source = fn['unpolished_source'] if polished else None
    if polished and not source and history and fn['matched_at'] is not None:
        # Older installations did not snapshot the pre-polish source. Restrict
        # recovery to a successful attempt recorded no later than a recorded match; use the earliest one so a later
        # recheck of polished C cannot become its own unpolished comparison.
        row = store.one('SELECT source FROM attempts WHERE function_id=? AND score=0 '
                        'AND created_at<=? AND (source_hash IS NOT NULL OR source IS NOT NULL) '
                        'ORDER BY id LIMIT 1', fn['id'], fn['matched_at'])
        source = row['source'] if row else None
    # What the polishing agents said the function does (readable.py reads it from the polished C's comment).
    description = fn['description'] if 'description' in fn.keys() else None
    folder = fn['source_folder'] if 'source_folder' in fn.keys() else None  # app/source_folders.py
    return {'polished':polished, 'unpolished_source':source, 'description':description or '', 'source_folder':folder or ''}

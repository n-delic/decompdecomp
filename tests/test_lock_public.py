"""uv.lock only names the public PyPI index and the project's own GitHub archives.

A `uv sync` on a machine whose environment points uv at a private mirror re-locks the file against that mirror, and the next
person's `uv sync` then fails resolving a host they cannot reach (#5488, then again). This fails any lock that names another index."""
import re
from pathlib import Path

LOCK = Path(__file__).resolve().parent.parent / 'uv.lock'


def test_the_lock_names_only_the_public_index():
    text = LOCK.read_text(encoding='utf-8')
    registries = set(re.findall(r'registry = "([^"]*)"', text))
    assert registries <= {'https://pypi.org/simple'}, f'uv.lock names a private index: {sorted(registries)}. Restore it with `git checkout origin/main -- uv.lock`, then run uv with `--frozen` and without UV_INDEX_URL/UV_DEFAULT_INDEX.'


def test_every_file_url_in_the_lock_is_public():
    hosts = set(re.findall(r'url = "https://([^/"]+)/', LOCK.read_text(encoding='utf-8')))
    assert hosts <= {'files.pythonhosted.org', 'github.com'}, f'uv.lock downloads from {sorted(hosts)}'

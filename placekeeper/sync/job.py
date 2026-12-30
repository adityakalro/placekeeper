"""Independent catalog discovery and progress jobs for the plugin registry."""
from collections import Counter
from contextlib import ExitStack
from dataclasses import replace

from placekeeper.errors import NeedsRecovery, ReadFailure
from placekeeper.storage import onboarding_lock, private_json
from placekeeper.sync import book_status
from placekeeper.sync.engine import sync_book


def combined_matches(matches):
    rows = []
    editions = {}
    for match in matches:
        edition = match.get('epub_sha256')
        if not edition or edition not in editions:
            row = dict(match)
            rows.append(row)
            if edition:
                editions[edition] = row
            continue
        row = editions[edition]
        # Prefer the library title over an Amazon filename and retain validation details.
        if match.get('services'):
            row['title'] = match['title']
            row['services'] = list(dict.fromkeys([*row.get('services', []), *match['services']]))
        for field, value in match.items():
            row.setdefault(field, value)
        if row['status'] == 'ready':
            row['status'] = match['status']
    return rows


def refresh_libraries(root, plugins):
    counts = Counter()
    matches = None
    for key, plugin in plugins.items():
        if plugin.discover is None or not all(k in plugins for k in plugin.catalog_requires):
            continue
        try:
            result = dict(plugin.discover(root, set(plugins)))
            if 'matches' in result:
                matches = (matches or []) + result.pop('matches')
            counts.update(result)
        except Exception:
            counts['discovery_error'] += 1
    return dict(counts) if matches is None else {**counts, 'matches': combined_matches(matches)}


def run_books(root, plugins, notify, *, dry_run=False):
    with onboarding_lock(root), ExitStack() as stack:
        readers = {
            key: replace(plugin, reader=stack.enter_context(plugin.reader_session(root)))
            if plugin.reader_session is not None else plugin
            for key, plugin in plugins.items()
        }
        return run_catalogs(root, plugins, readers, notify, dry_run)


def run_catalogs(root, plugins, readers, notify, dry_run):
    results = []
    aliases = book_status.listing_aliases(root)
    statuses = book_status.load(root, aliases)
    statuses_changed = False
    seen = set()
    for key, plugin in plugins.items():
        if not plugin.catalog_ready(plugins):
            continue
        try:
            for book in plugin.books(root):
                if isinstance(book, ReadFailure):
                    results.append(error_result(plugin.label, str(book)))
                    continue
                if book.key in seen:
                    continue
                seen.add(book.key)
                listing = aliases.get(book.key, book.key)
                if statuses.get(listing, {}).get('removed'):
                    book.release()
                    del book
                    continue
                notify('Syncing ' + book.title + '…')
                try:
                    result = sync_book(root, book, readers, dry_run=dry_run,
                                       mode=statuses.get(listing, {}).get('mode', 'automatic'))
                except Exception as error:
                    message = str(error) if isinstance(error, ReadFailure) else 'Could not open the book or a connected reader.'
                    result = error_result(book.title, message, retryable=isinstance(error, ReadFailure) and not isinstance(error, NeedsRecovery))
                finally:
                    book.release()
                if result.get('source') in plugins:
                    source = result['source']
                    result['message'] = result['message'].replace(source + ' →', plugins[source].label + ' →', 1)
                if not dry_run:
                    previous = statuses.get(listing, {})
                    updated = {'key': listing, 'title': book.title,
                        'mode': previous.get('mode', 'automatic'),
                        'reading_status': result.get('reading_status',
                            'reading' if result['status'] in ('synced', 'in_sync', 'preview') else previous.get('reading_status', 'unknown'))}
                    if updated != previous:
                        statuses[listing] = updated
                        statuses_changed = True
                results.append({'key': listing, 'title': book.title, **result})
                del book
        except Exception:
            results.append(error_result(plugin.label, 'Could not load the book catalog.'))
    if statuses_changed:
        private_json(root/'book-status.json', statuses)
    return results


def error_result(title, message, *, retryable=False):
    return {'title': title, 'status': 'error', 'writes': 0, 'message': message, 'retryable': retryable}

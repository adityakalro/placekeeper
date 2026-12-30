"""EPUB sources shared by discovery adapters."""
from contextlib import ExitStack
import json
from pathlib import Path
from .storage import records, book_path

class LibrarySource:
    def __init__(self, root, readest_auth=None):
        self.root=Path(root)
        self.stack=ExitStack()
        self.remote=None
        auth=Path(readest_auth) if readest_auth else self.root/'readest-device.json'
        if auth.is_file():
            from placekeeper.plugins.readest.client import ReadestSource
            self.remote=ReadestSource(auth)
            self.stack.callback(self.remote.close)
    def discovery_exclusions(self):
        path = self.root/'discovery-exclusions.json'
        return json.loads(path.read_text()) if path.exists() else {}

    def books(self):
        excluded = set(self.discovery_exclusions().get('epub_ids', ()))
        local = [book for book in records(self.root) if book['id'] not in excluded]
        # Prefer uploaded editions; Readest is an optional additional source.
        if self.remote:
            try:remote=self.remote.books()
            except (ValueError, OSError):
                if not local:raise
                remote=[]
        else:remote=[]
        titles={(b['title'].casefold(), b.get('author','').casefold()) for b in local}
        return local+[b for b in remote if b['id'] not in excluded
                      and (b['title'].casefold(), b.get('author','').casefold()) not in titles]
    def download(self, book, directory):
        if not book.get('local'):
            return self.remote.download(book,directory)
        return book_path(self.root,book['id'])
    def close(self):
        self.stack.close()

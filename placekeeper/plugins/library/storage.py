"""Bounded upload validation and private, atomic library storage."""
from hashlib import sha256
from pathlib import Path
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from zipfile import ZipFile, BadZipFile
from placekeeper.storage import private_json
from .optimizer import OPTIMIZED_FILENAME
import json

MAX_UPLOAD=64*1024*1024
MAX_EXPANDED=256*1024*1024
MAX_ACSM=1024*1024
EPUB_TYPE="application/epub+zip"
ACSM_TYPE="application/vnd.adobe.adept+xml"
DC="{http://purl.org/dc/elements/1.1/}"

def record(root,key):
    # Validate the identity before constructing paths; one-book operations must
    # not scan or deserialize every metadata file in the library.
    book_path(root,key)
    return json.loads((Path(root)/'library'/key/'metadata.json').read_text())


def delete_upload(root, key):
    directory = book_path(root, key).parent
    if directory.is_symlink() or not (directory / 'metadata.json').is_file():
        raise ValueError('Upload not found.')
    # Remove the whole entry from the catalog atomically before cleanup.
    with tempfile.TemporaryDirectory(dir=directory.parent, prefix='.delete-') as trash:
        directory.rename(Path(trash) / key)


def records(root, *, include_acsm=False):
    directory=Path(root)/'library'
    if not directory.exists():return []
    books = [json.loads(p.read_text()) for p in sorted(directory.glob('*/metadata.json'))
             if re.fullmatch('[a-f0-9]{32}', p.parent.name)]
    return books if include_acsm else [book for book in books if book.get('format') != 'acsm']

def epub_title_author(archive):
    def xml(name):
        info=archive.getinfo(name)
        if info.file_size>2*1024*1024:raise ValueError('EPUB metadata is too large.')
        raw=archive.read(name)
        if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():raise ValueError('Unsupported EPUB metadata.')
        return ET.fromstring(raw)
    container=xml('META-INF/container.xml')
    package=next(e.attrib['full-path'] for e in container.iter() if e.tag.endswith('}rootfile'))
    metadata=xml(package)
    return metadata_field(metadata, 'title'), metadata_field(metadata, 'creator')


def metadata_field(xml, name):
    return next((''.join(e.itertext()).strip() for e in xml.iter(DC + name)), '')


def acsm_title_author(path):
    try:
        xml = path.read_bytes().decode('utf-8-sig')
        if '\x00' in xml or '<!DOCTYPE' in xml or '<!ENTITY' in xml:
            raise ValueError
        token = ET.fromstring(xml)
        if token.tag != '{http://ns.adobe.com/adept}fulfillmentToken':
            raise ValueError
    except (ValueError, ET.ParseError):
        raise ValueError('Choose a valid ACSM file.') from None
    return metadata_field(token, 'title')[:500] or 'Adobe download', metadata_field(token, 'creator')[:500]


def save(root, stream, size, *, content_type=EPUB_TYPE):
    if content_type not in (EPUB_TYPE, ACSM_TYPE):
        raise ValueError('Choose an EPUB or ACSM file.')
    extension = 'acsm' if content_type == ACSM_TYPE else 'epub'
    if extension == 'acsm':
        if not 0 < size <= MAX_ACSM:
            raise ValueError('Choose an ACSM file up to 1 MiB.')
    elif not 0 < size <= MAX_UPLOAD:
        raise ValueError('EPUBs must be no larger than 64 MiB.')
    directory=Path(root)/'library';directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.upload-',dir=directory) as temporary:
        path=Path(temporary)/('book.'+extension)
        remaining=size;fingerprint=sha256()
        with path.open('wb') as output:
            os.chmod(path,0o600)
            while remaining:
                block=stream.read(min(65536,remaining))
                if not block:raise ValueError('Upload was interrupted.')
                remaining-=len(block);fingerprint.update(block);output.write(block)
        title, author = acsm_title_author(path) if extension == 'acsm' else validate_epub(path)
        key=fingerprint.hexdigest()[:32]
        target=directory/key
        if target.exists():return json.loads((target/'metadata.json').read_text())
        # A predictable safe filename is also the CrossPoint sync identity.
        filename=(re.sub(r'[^a-zA-Z0-9 .()-]','_',title).strip(' .')[:80] or 'Book')+'-'+key[:8]+'.'+extension
        book={'id':key,'title':title,'author':author,'filename':filename,'local':True,'sha256':fingerprint.hexdigest()}
        if extension == 'acsm':
            book['format'] = 'acsm'
        if extension == 'epub':
            from .optimizer import optimize_epub
            optimized = path.with_name(OPTIMIZED_FILENAME)
            try:
                if optimize_epub(path, optimized):
                    optimized.chmod(0o600)
                    book['crosspoint_optimized'] = True
            except (ImportError, OSError, BadZipFile, RuntimeError, NotImplementedError, ValueError):
                optimized.unlink(missing_ok=True)
        private_json(Path(temporary)/'metadata.json',book)
        os.rename(temporary,target)
        return book

def validate_epub(path):
    try:
        with ZipFile(path) as archive:
            entries=archive.infolist()
            if len({e.filename for e in entries})!=len(entries):raise ValueError('EPUB contains duplicate entries.')
            if len(entries)>10000 or sum(e.file_size for e in entries)>MAX_EXPANDED:
                raise ValueError('EPUB contents exceed the library limits.')
            if archive.getinfo('mimetype').file_size>100:raise ValueError('Invalid EPUB type.')
            if archive.read('mimetype')!=b'application/epub+zip':raise ValueError('Choose a valid EPUB file.')
            title,author=epub_title_author(archive)
            if not title or len(title)>500:raise ValueError('EPUB needs a valid title.')
    except (BadZipFile,KeyError,StopIteration,ET.ParseError,RuntimeError,NotImplementedError):
        raise ValueError('Choose a valid, unencrypted EPUB file.') from None
    return title, author


def book_path(root,key, *, acsm=False, crosspoint=False):
    if not isinstance(key,str) or not re.fullmatch('[a-f0-9]{32}',key):raise ValueError('Unknown EPUB.')
    name = 'book.acsm' if acsm else OPTIMIZED_FILENAME if crosspoint else 'book.epub'
    return Path(root)/'library'/key/name

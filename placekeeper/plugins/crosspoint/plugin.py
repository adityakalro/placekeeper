"""CrossPoint plugin registration and account setup."""
from placekeeper.plugins.contracts import Plugin
from placekeeper.plugins.lazy import deferred
from placekeeper.storage import private_json

FILE = 'crosspoint-auth.json'


def setup(root, pending, action, data):
    from .client import SERVER, authenticate
    username = str(data.get('username', '')).strip()
    password = str(data.get('password', ''))
    if not username or not password:
        raise ValueError('Enter the sync username and password used on your X4.')
    key = authenticate(username, password)
    private_json(root/FILE, {'username': username, 'auth_key': key, 'server': SERVER,
                            'purpose': 'User-approved manual reading-progress sync'})
    return {'connected': True}


PLUGIN = Plugin('crosspoint', 'CrossPoint', (FILE,),
    'Use the sync account configured on your X4. Enable Send Metadata and sync each book once for title/author matching; filename matching remains available for older readers. Placekeeper saves the sign-in key.',
    actions=({'id': 'start', 'label': 'Connect CrossPoint',
              'fields': [{'name': 'username', 'label': 'Sync username'},
                         {'name': 'password', 'label': 'Sync password', 'type': 'password'}]},),
    setup=setup, reader=deferred(__package__+'.reader', 'open_reader'),
    reader_session=deferred(__package__+'.reader', 'reader_session'))

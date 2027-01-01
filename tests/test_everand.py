import io
from ipaddress import ip_network
import re
import socket
from threading import Thread
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from placekeeper.plugins.everand.manual import handle
from placekeeper.plugins.library.storage import save, book_path, delete_upload
from placekeeper.sync.worker import manual_action
from placekeeper.web.app import Jobs, handler_for
from placekeeper.web.setup import Connections


class ManualTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        epub = (Path(__file__).parent/'fixtures/Placekeeper Progress Test.epub').read_bytes()
        key = save(self.root, io.BytesIO(epub), len(epub))['id']
        self.state = book_path(self.root, key).with_name('everand.json')
        self.base = dict(service='everand', id=key, confirmed=True)
        self.ebook = dict(self.base, format='ebook', action='save', section=2, offset=5000,
                          toc='\n'.join(f'Checkpoint {i}' for i in range(1, 5)))
        self.audio = dict(self.base, format='audio', action='save', section=3, offset=30,
                          toc='\n'.join(f'120 Checkpoint {i}' for i in range(1, 5)))

    def test_worker_both_directions_and_independent_positions(self):
        connections = Connections(self.root)
        with self.assertRaisesRegex(ValueError, 'Enable'):
            manual_action(self.root, self.ebook)
        connections.apply('everand', 'enable', {'consent': True})
        self.assertFalse(connections.ready())
        def run(data, **changes):
            return manual_action(self.root, {**data, **changes})
        self.assertEqual(run(self.ebook, action='headings', confirmed=False)['headings'],
                         self.ebook['toc'].splitlines())
        self.assertFalse(self.state.exists())
        self.assertEqual(run(self.ebook)['summary']['matched'], 4)
        self.assertEqual(run(self.audio, action='preview')['target'], '2. Checkpoint 2 · 60s into section')
        self.assertEqual(set(run(self.base, action='open')['saved']), {'ebook'})
        saved = run(self.audio)['saved']
        self.assertEqual(saved['ebook']['offset'], 5000)
        self.assertEqual(saved['audio']['offset'], 30)
        self.assertEqual(run(self.ebook, action='preview')['target'].split(' · ')[0], '3. Checkpoint 3')
        self.assertAlmostEqual(float(run(self.ebook, action='preview')['target'].split(' · ')[1].split('%')[0]), 25, delta=.05)
        self.assertEqual(run(self.base, action='open')['saved'], saved)
        self.assertEqual(set(run(self.audio, action='clear')['saved']), {'ebook'})
        connections.apply('everand', 'disconnect', {'confirm': True})
        with self.assertRaisesRegex(ValueError, 'Enable'):
            run(self.audio)
        delete_upload(self.root, self.base['id'])
        self.assertFalse(self.state.exists())

    def test_manual_http_csrf_and_setup(self):
        jobs = Jobs(self.root)
        handler = handler_for(jobs, {'localhost'}, [ip_network('127.0.0.0/8')])

        def request(path, data=None, token=''):
            payload = json.dumps(data).encode() if data else b''
            method = 'POST' if data else 'GET'
            headers = (f'{method} {path} HTTP/1.0\r\nHost: localhost\r\nOrigin: http://localhost\r\n'
                       f'X-Placekeeper: {token}\r\nContent-Length: {len(payload)}\r\n\r\n')
            client, server = socket.socketpair()
            def serve():
                with server:
                    handler(server, ('127.0.0.1', 5000), None)
            thread = Thread(target=serve)
            thread.start()
            with client, client.makefile('rb') as reader:
                client.sendall(headers.encode() + payload)
                head, body = reader.read().split(b'\r\n\r\n', 1)
            thread.join()
            return int(head.split()[1]), body.decode()

        token = re.search("'X-Placekeeper':'([^']+)'", request('/')[1])[1]
        self.assertEqual(json.loads(request('/api/library')[1])['manual'], [])
        self.assertEqual(request('/api/manual', self.audio)[0], 403)
        self.assertEqual(request('/api/manual', self.audio, token)[0], 400)
        jobs.connections.apply('everand', 'enable', {'consent': True})
        self.assertEqual(json.loads(request('/api/library')[1])['manual'], ['everand'])
        code, body = request('/api/manual', self.audio, token)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)['saved']['audio']['offset'], 30)

    def test_errors_preserve_previous_position(self):
        handle(self.root, self.audio)
        original = self.state.read_bytes()
        for changes in [dict(offset=120), dict(offset=-1), dict(section=True), dict(section=0),
                        dict(confirmed=False), dict(id='../'), dict(id='0'*32), dict(toc='0 test'),
                        dict(toc='60 Checkpoint 1\n60 Checkpoint 1'),
                        dict(toc='60 Checkpoint 2\n60 Checkpoint 1')]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                handle(self.root, {**self.audio, **changes})
        self.assertEqual(self.state.read_bytes(), original)
        old = json.loads(original)
        old['audio']['version'] = -1
        self.state.write_text(json.dumps(old))
        with self.assertRaisesRegex(ValueError, 'mapping changed'):
            handle(self.root, dict(self.ebook, action='preview'))

    def test_no_idle_clients_or_manual_jobs(self):
        subprocess.run([sys.executable, '-c', """
import sys
from pathlib import Path
from placekeeper.web.app import Jobs, handler_for
from placekeeper.web.setup import Connections
from placekeeper.sync.job import refresh_libraries, run_books
root = Path(sys.argv[1])
connections = Connections(root)
for enabled in (False, True):
    if enabled:
        connections.apply('everand', 'enable', {'consent': True})
    plugins = connections.connected()
    assert ('everand' in plugins) == enabled
    assert refresh_libraries(root, plugins) == {}
    assert run_books(root, plugins, lambda _: None) == []
    for module in ('everand.manual', 'libby.client', 'crosspoint.client', 'kindle.reader', 'readest.client'):
        assert 'placekeeper.plugins.' + module not in sys.modules, module
""", str(self.root)], check=True)

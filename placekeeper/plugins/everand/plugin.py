"""Manual only. Never register a scheduled reader or a catalog."""
from placekeeper.plugins.contracts import Plugin
from placekeeper.plugins.lazy import deferred

FILE = 'everand-manual.json'


def enable(root, pending, action, data):
    from placekeeper.storage import private_json
    private_json(root / FILE, {'enabled': True})
    return {'connected': True}


PLUGIN = Plugin('everand', 'Everand (manual)', (FILE,),
    'Sign in with Google only in Everand. Enable local checkpoints under Library uploads. '
    'No account connection, automatic reads or writes. Disabling keeps your checkpoints.',
    actions=({'id': 'enable', 'label': 'Enable checkpoints',
              'consent': 'Save local checkpoints with my EPUBs.'},),
    setup=enable, manual=deferred(__package__ + '.manual', 'handle'))

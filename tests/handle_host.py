import copy
import gc
import importlib.util
from pathlib import Path
import pickle
import weakref
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import handles as h


def fails(kind, call, *args, status=None):
    try:
        call(*args)
    except kind as error:
        if status is not None:
            assert error.status == status, error
        return str(error)
    raise AssertionError('expected ' + kind.__name__)


def use(i):
    text = f'тест {i} 🐈'
    with h.try_create('!' + text, b'\x00abc') as obj:
        assert h.label(obj) == text
        assert h.fetch(obj) == b'abc'
        for k in range(256):
            data = bytes([0, i, k, 0, 255])
            assert h.replace_data(obj, data, bool(k % 2)) == data[1-k % 2:]
            assert h.fetch(obj) == data[1-k % 2:]
            assert fails(h.SakustError, h.fail, obj, text, status=3) == text
        assert not obj.closed
    obj.close()
    assert obj.closed
    fails(h.SakustError, h.label, obj, status=1)


with ThreadPoolExecutor(max_workers=6) as pool:
    list(pool.map(use, range(32)))

spec = importlib.util.spec_from_file_location('separate', Path(h.__file__))
separate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(separate)
fails(TypeError, h.SakustHandle)
fails(TypeError, h.fetch, 1)
assert fails(h.SakustError, h.try_create, 'пусто', b'', status=3) == 'пусто'
with h.create('!first', b'\x01\x02') as obj:
    fails(TypeError, separate.fetch, obj)
    for op in (copy.copy, copy.deepcopy, pickle.dumps):
        fails(TypeError, op, obj)
    fails(h.SakustError, h.fail, obj, 'x\0y', status=1)
    assert not obj.closed
    assert 'cache trap' in fails(h.SakustError, h.crash, obj, status=2)
    assert obj.closed
    fails(h.SakustError, h.fetch, obj, status=1)

obj = h.create('!second', b'\xff')
token = obj._id
ref = weakref.ref(obj)
del obj
gc.collect()
assert ref() is None and h._release(token) == 1

# If wrapping a new state fails, the native allocation must be released.
calls = []
release = h._release
with patch.object(h, '_release', lambda i: calls.append(i) or release(i)), patch.object(h._weakref, 'finalize', side_effect=MemoryError):
    fails(MemoryError, h.create, '!fail', b'bytes')
assert len(calls) == 1 and release(calls[0]) == 1
assert h.ping(41) == 42

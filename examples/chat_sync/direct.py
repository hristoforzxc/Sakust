"""Keep two independent chat sessions inside the current Python process."""

from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / 'build'))
import sync


EVENT = struct.Struct('<IIII')


def main():
    message = EVENT.pack(0, 1, 0, 90)
    batch = message + EVENT.pack(1, 1, 0, 12) + message
    with sync.start(2) as live, sync.start(2) as other:
        print('accepted', sync.apply(live, batch, True))
        print('replayed', sync.apply(live, batch, True))
        print('independent', sync.pending(other, 0), sync.pending(other, 1))
        checkpoint = sync.snapshot(live)
        receipt = EVENT.pack(0, 2, 2, 0)
        try:
            sync.apply(live, receipt + EVENT.pack(1, 3, 0, 40), True)
        except sync.SakustError as error:
            if error.status != 3 or 'gap' not in str(error):
                raise
            print(error)
        else:
            raise RuntimeError('accepted a sequence gap')
        if sync.snapshot(live) != checkpoint:
            raise RuntimeError('incomplete rollback')
        print('after rollback', sync.pending(live, 0), sync.pending(live, 1))
        sync.apply(live, receipt + EVENT.pack(1, 2, 0, 40), True)
        checkpoint = sync.snapshot(live)
        sync.load(other, checkpoint)
        sync.apply(other, EVENT.pack(1, 3, 2, 0), True)
        print('updated copy', sync.pending(other, 0), sync.pending(other, 1))
    with sync.restore(checkpoint, 2) as restored:
        print('restored', sync.pending(restored, 0), sync.pending(restored, 1))


if __name__ == '__main__':
    main()

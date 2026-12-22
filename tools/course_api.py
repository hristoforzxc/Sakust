"""Small loopback peer shared by the HTTP lesson and the offline checks."""

import argparse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from urllib.parse import parse_qs, urlsplit


class Inventory(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, status, obj):
        data = json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode('utf-8', 'backslashreplace')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == '/cut':
            # The prefix is valid JSON by itself. Only the transport knows
            # that the promised message has not arrived in full.
            self.send_response(200)
            self.send_header('Content-Length', '2')
            self.end_headers()
            self.wfile.write(b'5')
            self.close_connection = True
            return
        if url.path == '/stock':
            names = parse_qs(url.query).get('item', [])
            if names == ['чай + кофе']:
                self.send_json(200, {'item': names[0], 'stock': 5})
                return
        self.send_json(404, {'error': 'not found'})

    def do_POST(self):
        if self.path != '/echo':
            return self.send_json(404, {'error': 'not found'})
        if self.headers.get_content_type() != 'application/json':
            return self.send_json(415, {'error': 'expected JSON'})
        size = self.headers.get('Content-Length', '')
        if len(size) > 6 or not size.isdecimal() or int(size) > 65536:
            return self.send_json(413, {'error': 'invalid body length'})
        try:
            value = json.loads(self.rfile.read(int(size)).decode('utf-8'))
        except (ValueError, RecursionError):
            return self.send_json(400, {'error': 'invalid JSON'})
        self.send_json(200, value)


@contextmanager
def serve(port=0):
    with ThreadingHTTPServer(('127.0.0.1', port), Inventory) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    with ThreadingHTTPServer(('127.0.0.1', parser.parse_args().port), Inventory) as server:
        print(f'http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

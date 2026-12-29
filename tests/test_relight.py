"""A good picture that is a little too dark is corrected; a wrong time of day is still held; reasons are visible."""
import http.server, json, threading, unittest
from PIL import Image
from flux_ref_worker import MAX_LIGHT_SHIFT, brightness, relight
from studio import request_local_json


class Relight(unittest.TestCase):
    def picture(self, *values):
        im = Image.new('RGB', (len(values) * 10, 10))
        for i, v in enumerate(values): im.paste((v, v, v), (i * 10, 0, i * 10 + 10, 10))
        return im

    def test_dark_picture_is_lifted_inside_the_limit_keeping_order_black_and_white(self):
        out = relight(self.picture(0, 10, 40, 60, 255), 130, 40); self.assertLessEqual(abs(brightness(out) - 130), 40)
        row = [out.getpixel((i * 10 + 5, 5))[0] for i in range(5)]; self.assertEqual(row, sorted(set(row))); self.assertEqual((row[0], row[-1]), (0, 255))

    def test_day_in_place_of_night_is_held_not_darkened(self):
        with self.assertRaisesRegex(ValueError, 'light'): relight(self.picture(140, 140), 81, 40) # measured on a real failed panel

    def test_picture_already_inside_the_limit_is_untouched(self):
        im = self.picture(80, 90); self.assertEqual(relight(im, 100, 40).tobytes(), im.tobytes())

    def test_wrong_time_of_day_is_not_disguised(self):
        with self.assertRaisesRegex(ValueError, 'light'): relight(self.picture(10, 20), 180, MAX_LIGHT_SHIFT)

    def test_client_shows_the_workers_reason(self):
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length'])); b = json.dumps({'error': 'Panel light\nis wrong' + 'x' * 900}).encode(); self.send_response(422); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
        srv = http.server.HTTPServer(('127.0.0.1', 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with self.assertRaisesRegex(ValueError, 'HTTP 422.*Panel light is wrong') as e: request_local_json(f'http://127.0.0.1:{srv.server_port}/render', {})
            self.assertLess(len(str(e.exception)), 400)
        finally: srv.shutdown(); srv.server_close()


if __name__ == '__main__':
    unittest.main()

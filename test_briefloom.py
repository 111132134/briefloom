import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import briefloom as b

HERE = Path(__file__).resolve().parent
FEEDS = sorted((HERE / 'examples').glob('*'))


class BriefloomTests(unittest.TestCase):
    def setUp(self):
        self.stories = [story for file in FEEDS for story in b.read_feed(str(file), False)]

    def test_three_formats_and_tracking_dedup(self):
        self.assertEqual(len(self.stories), 5)
        ranked = b.rank(self.stories, ['MOTION', 'motion'])
        self.assertEqual(len(ranked), 4)
        self.assertEqual(ranked[0].date, '2026-03-21T10:40:00Z')
        self.assertEqual(ranked[0].sources, ['Atelier Dispatch', '小满周刊'])
        self.assertEqual(ranked[0].url, 'https://atelier.example/motion')
        self.assertEqual(ranked[0].matches, ['motion'])
        self.assertEqual(ranked[1].url, 'https://radar.example/sound')

    def test_since_exclude_quota(self):
        self.assertEqual(len(b.rank(self.stories, since=b.date_utc('2026-03-21'))), 3)
        self.assertEqual(len(b.rank(self.stories, exclude=['离线'])), 3)
        self.assertEqual(len(b.rank(self.stories, per_source=1)), 3)
        self.assertEqual(self.stories[0].sources, ['Atelier Dispatch'])

    def test_source_markup_is_not_active(self):
        raw = {'items': [{'title': '<img src=x onerror=alert(1)>', 'url':'javascript:alert(1)',
                          'content_html':'<style>body{}</style>Safe<script>alert(2)</script>'}]}
        stories = b.parse(json.dumps(raw).encode())
        self.assertFalse(stories[0].url)
        self.assertEqual(stories[0].summary, 'Safe')
        self.assertNotIn('<img', b.render(stories, 'html'))
        self.assertNotIn('<img', b.render(stories, 'md'))

    def test_clean_url(self):
        self.assertEqual(b.clean_url('https://EXAMPLE.com:443/3?ref=4&fbclid=a#sec'),
                         'https://example.com/3?ref=4#sec')
        for bad in ['file:///x', 'https://[invalid', 'https://a:b@c', 'https://x:bad', 'data:text/html,']:
            self.assertEqual(b.clean_url(bad), '')

    def test_opt_in_only(self):
        with patch.object(b, 'build_opener') as opener:
            with self.assertRaises(ValueError):
                b.read_feed('https://example.org/rss', False)
            with self.assertRaises(ValueError):
                b.read_feed('http://example.org/rss', True)
            opener.assert_not_called()

    def test_invalid_dtd_size_and_empty(self):
        for data in [b'<!DOCTYPE rss><rss/>', b'<html/>', b'{"items":[3]}', b'x'*(b.MAX_BYTES+1)]:
            with self.assertRaises(ValueError):
                b.parse(data)
        self.assertEqual(b.parse(b'<rss><channel/></rss>'), [])
        self.assertEqual(b.render([], 'json'), '[]\n')

    def test_cli_output_and_refusal_to_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'test.json'
            args = [sys.executable, HERE / 'briefloom.py', *FEEDS, '--format', 'json', '-o', path]
            subprocess.run(args, check=True)
            before = path.read_bytes()
            self.assertEqual(len(json.loads(before)), 4)
            self.assertEqual(subprocess.run(args, capture_output=True).returncode, 2)
            self.assertEqual(path.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()

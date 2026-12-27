import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import briefloom as b


def item(source, url, title, date):
    return b.Story(title, url, 'available on ' + source, date, [source], [])


class Editions(unittest.TestCase):
    def setUp(self):
        self.stories = [
            item('new', 'https://a.example/1', 'Two minutes of rain', '2026-05-03'),
            item('local', 'https://b.example/2', 'A postcard from Kyoto', '2026-05-02'),
            item('mirror', 'https://a.example/1', 'A postcard from Kyoto', '2026-05-01'),
        ]

    def test_bridge_merges_both_earlier_groups(self):
        merged = b.rank(self.stories, ['mirror'])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].sources, ['new', 'local', 'mirror'])
        self.assertEqual(merged[0].matches, ['mirror'])
        self.assertEqual(merged[0].title, 'Two minutes of rain')
        self.assertEqual(self.stories[0].sources, ['new'])

    def test_url_only_keeps_daily_columns_with_the_same_title(self):
        self.assertEqual(len(b.rank(self.stories, url_only=True)), 2)

    def test_old_link_skips_updated_story_and_other_aliases(self):
        previous = {('url', self.stories[1].url)}
        self.assertEqual(b.rank(self.stories, seen=previous), [])
        self.assertEqual(len(b.rank(self.stories, seen=previous, url_only=True)), 1)

    def test_newest_without_url_retains_old_link_and_description(self):
        fresh = item('new', '', 'A test with one link', '2026-05-07')
        fresh.summary = ''
        old = item('old', 'https://example.org/item', fresh.title, '2026-05-04')
        merged = b.rank([fresh, old])[0]
        self.assertEqual((merged.url, merged.summary), (old.url, old.summary))

    def test_previous_cli(self):
        src = Path(__file__).resolve().parent
        cli = [sys.executable, src/'briefloom.py', *sorted((src/'examples').glob('*')), '--format', 'json']
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp)/'edition.json'
            subprocess.run([*cli, '--limit', '2', '-o', first], check=True)
            rows = json.loads(subprocess.check_output([*cli, '--previous', first]))
            self.assertEqual(len(rows), 2)
            self.assertFalse(set(r['url'] for r in rows) & set(r['url'] for r in json.loads(first.read_bytes())))
            invalid = Path(tmp)/'wrong.json'
            invalid.write_text('[{"title":"missed URL"}]')
            out = subprocess.run([*cli, '--previous', invalid], capture_output=True)
            self.assertEqual((out.returncode, out.stdout), (2, b''))

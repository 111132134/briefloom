#!/usr/bin/env python3
"""Turn RSS, Atom and JSON Feed sources into one ranked reading list."""
import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
import unicodedata
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request
import xml.etree.ElementTree as ET

MAX_BYTES = 8 * 1024 * 1024
TRACKING = {'fbclid', 'gclid', 'mc_cid', 'mc_eid', 'msclkid'}


def date_utc(value):
    if not value:
        return ''
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        try:
            stamp = parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return ''
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    try:
        return stamp.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    except OverflowError:
        return ''


def clean_url(value, base=''):
    """Only generate clickable HTTP(S) links. Keep identifiers and fragments."""
    if not value or any(c.isspace() or ord(c) < 32 or c == '\\' for c in value):
        return ''
    try:
        parts = urlsplit(urljoin(base, value))
        if (parts.scheme not in ('http', 'https') or not parts.hostname
                or parts.username is not None):
            return ''
        port = parts.port
    except ValueError:
        return ''
    host = parts.hostname.lower()
    if ':' in host:
        host = f'[{host}]'
    if port is not None and port != (443 if parts.scheme == 'https' else 80):
        host += f':{port}'
    pairs = ((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if k.lower() not in TRACKING and not k.lower().startswith('utm_'))
    return urlunsplit((parts.scheme, host, parts.path or '/', urlencode(list(pairs)), parts.fragment))


class TextOnly(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ignore = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.ignore += 1

    def handle_endtag(self, tag):
        if tag in ('script', 'style') and self.ignore:
            self.ignore -= 1

    def handle_data(self, text):
        if not self.ignore:
            self.parts.append(text)


def plain(html):
    parser = TextOnly()
    parser.feed(html)
    parser.close()
    return ' '.join(' '.join(parser.parts).split())


@dataclass
class Story:
    title: str
    url: str
    summary: str
    date: str
    sources: list[str]
    matches: list[str]


def story(title, href, description, date, source, base, *, is_html=True):
    if not all(isinstance(s, str) for s in (title, href, description, date, source, base)):
        raise ValueError('expected strings for title, URL, summary, authoring source and date')
    summary = plain(description) if is_html else ' '.join(description.split())
    title = ' '.join(title.split()) or summary[:90]
    if not title:
        raise ValueError('item has neither a title nor readable text')
    return Story(title, clean_url(href.strip(), base), summary, date_utc(date),
                 [' '.join(source.split()) or 'Untitled feed'], [])


def local(node):
    return node.tag.rpartition('}')[2]


def field(node, *names):
    for name in names:
        for child in node:
            if local(child) == name:
                return ''.join(child.itertext()).strip()
    return ''


def parse(data, origin=''):
    if len(data) > MAX_BYTES:
        raise ValueError('feed exceeds 8 MiB')
    text = data.decode('utf-8-sig').lstrip()
    if text.startswith('{'):
        doc = json.loads(text)
        if not isinstance(doc.get('items'), list):
            raise ValueError('JSON Feed needs an items array')
        if not doc['items'] and not str(doc.get('version', '')).startswith('https://jsonfeed.org/'):
            raise ValueError('empty items array without a JSON Feed version')
        items = []
        for entry in doc['items']:
            if not isinstance(entry, dict):
                raise ValueError('each feed item must be an object')
            items.append(story(entry.get('title', ''), entry.get('url', ''),
                               entry.get('summary') or entry.get('content_text') or entry.get('content_html', ''),
                               entry.get('date_published') or entry.get('date_modified', ''),
                               doc.get('title', 'JSON Feed'), doc.get('home_page_url') or origin,
                               is_html=not (entry.get('summary') or entry.get('content_text'))))
        return items
    if re.search(r'<!DOCTYPE|<!ENTITY', text, re.I) or '\0' in text:
        raise ValueError('only UTF-8 feeds without DTDs are supported')
    root = ET.fromstring(text)
    atom = local(root) == 'feed'
    if atom:
        parent = root
    elif local(root) in ('rss', 'RDF'):
        parent = next((el for el in root if local(el) == 'channel'), None)
        if parent is None:
            raise ValueError('RSS has no channel')
    else:
        raise ValueError('expected RSS, Atom or JSON Feed')
    source = field(parent, 'title')
    items = []
    xml_base = '{http://www.w3.org/XML/1998/namespace}base'
    base = urljoin(origin, root.get(xml_base, '') if atom else field(parent, 'link'))
    for el in (root if local(root) == 'RDF' else parent):
        if local(el) != ('entry' if atom else 'item'):
            continue
        link = field(el, 'link')
        if atom:
            link = next((c.get('href', '') for c in el if local(c) == 'link'
                         and c.get('rel', 'alternate') == 'alternate'), '')
        items.append(story(field(el, 'title'), link, field(el, 'summary', 'description', 'content', 'encoded'),
                           field(el, 'published', 'pubDate', 'date', 'updated'), source,
                           urljoin(base, el.get(xml_base, ''))))
    return items


def rank(stories, boosts=(), exclude=(), since='', per_source=None):
    """Merge exact URL duplicates or substantial equal headlines, newest first."""
    boosts = list(dict.fromkeys(w.strip().casefold() for w in boosts if w.strip()))
    excluded = [s.casefold() for s in exclude if s]
    seen = {}
    unique = []
    for item in sorted(stories, key=lambda x: x.date, reverse=True):
        if since and item.date < since:
            continue
        text = (item.title + ' ' + item.summary).casefold()
        if any(w in text for w in excluded):
            continue
        title = unicodedata.normalize('NFKC', item.title).casefold()
        keys = [('url', item.url)] if item.url else []
        if len(title) >= 12 or not keys:
            keys.append(('title', title))
        existing = next((seen[key] for key in keys if key in seen), None)
        if existing:
            existing.sources = list(dict.fromkeys(existing.sources + item.sources))
        else:
            existing = Story(item.title, item.url, item.summary, item.date, item.sources[:],
                             [w for w in boosts if w in text])
            unique.append(existing)
        for key in keys:
            seen.setdefault(key, existing)
    counts = {}
    result = []
    for item in sorted(unique, key=lambda x: len(x.matches), reverse=True):
        source = item.sources[0]
        if per_source and counts.get(source, 0) >= per_source:
            continue
        counts[source] = counts.get(source, 0) + 1
        result.append(item)
    return result


def summary(s):
    return s if len(s) <= 240 else s[:239].rstrip() + '…'


def md(s):
    return re.sub(r'([\\\[\]`*_#|!~>])', r'\\\1', escape(s, quote=False))


def render(items, fmt):
    if fmt == 'json':
        return json.dumps([asdict(x) for x in items], ensure_ascii=False, indent=2) + '\n'
    lines = []
    for number, item in enumerate(items, 1):
        meta = '  /  '.join([item.date[:10] or 'Undated', ' + '.join(item.sources), *item.matches])
        if fmt == 'html':
            title = escape(item.title)
            if item.url:
                title = f'<a href="{escape(item.url)}" rel="noreferrer">{title}</a>'
            lines.append(f'<article><small>{number:02d} &nbsp; {escape(meta)}</small>'
                         f'<h2>{title}</h2><p>{escape(summary(item.summary))}</p></article>')
        else:
            title = md(item.title)
            if item.url:
                href = item.url.replace('<', '%3C').replace('>', '%3E')
                title = f'[{title}](<{href}>)'
            lines.append(f'## {number}. {title}\n\n{md(meta)}\n\n{md(summary(item.summary))}\n')
    if fmt == 'md':
        return '# Briefloom\n\n' + ('\n'.join(lines) or 'No matching stories.\n')
    return f'''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer"><title>Briefloom · Reading list</title>
<style>
body{{max-width:760px;margin:6vh auto;padding:0 6vw 5vh;background:#f6f6ed;color:#16372f;font:17px/1.55 system-ui}}
header{{display:flex;justify-content:space-between;align-items:baseline;border-bottom:4px solid}}
h1{{font:italic bold clamp(36px,7vw,70px) Georgia;margin:.2em 0;letter-spacing:-.055em}}
h2{{font:600 clamp(23px,4vw,33px)/1.2 Georgia,serif;margin:.32em 0}}
article{{border-bottom:1px solid #b9c9be;padding:24px 0;overflow-wrap:anywhere;break-inside:avoid}}
small{{color:#255f52;font:600 13px ui-monospace,monospace}}a{{color:inherit;text-decoration-color:#e7b65a;text-underline-offset:4px}}
a:hover{{color:#227759}}p{{color:#394f49;margin:.6em 0 0}}
</style><header><h1>Briefloom</h1><small>{len(items)} stories</small></header>
<main>{''.join(lines) or '<p>No matching stories.</p>'}</main></html>
'''


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_feed(path, online):
    if '://' in path:
        if not online or not path.startswith('https://') or not clean_url(path):
            raise ValueError('remote feeds require --online and an HTTPS URL without user info')
        request = Request(path, headers={'User-Agent': 'Briefloom/1.0'})
        with build_opener(NoRedirect).open(request, timeout=12) as response:
            return parse(response.read(MAX_BYTES + 1), path)
    with Path(path).open('rb') as fh:
        return parse(fh.read(MAX_BYTES + 1))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('sources', nargs='+', help='UTF-8 file or explicit HTTPS feed')
    p.add_argument('--online', action='store_true', help='allow fetching HTTPS feeds (no redirects)')
    p.add_argument('--boost', action='append', default=[], metavar='TERM', help='prioritize a term, repeatable')
    p.add_argument('--exclude', action='append', default=[], metavar='TERM')
    p.add_argument('--limit', type=int, default=25)
    p.add_argument('--per-source', type=int)
    p.add_argument('--since', default='', help='ISO 8601 UTC cutoff')
    p.add_argument('--format', choices=('md', 'json', 'html'), default='md')
    p.add_argument('-o', '--output', type=Path, help='write to a new file')
    args = p.parse_args()
    since = date_utc(args.since)
    if args.since and not since:
        p.error('invalid cutoff')
    if args.limit < 1 or (args.per_source is not None and args.per_source < 1):
        p.error('limits must be positive')
    all_items = []
    for i, path in enumerate(args.sources, 1):
        try:
            all_items.extend(read_feed(path, args.online))
        except HTTPError as exc:
            hint = ' · use the final HTTPS address directly' if 300 <= exc.code < 400 else ''
            p.error(f'feed {i}: HTTP {exc.code}{hint}')
        except (ValueError, OSError, ET.ParseError, RecursionError) as exc:
            message = type(exc).__name__ if '://' in path else str(exc)
            p.error(f'feed {i}: {message}')
    result = rank(all_items, args.boost, args.exclude, since, args.per_source)[:args.limit]
    output = render(result, args.format)
    if args.output:
        try:
            with args.output.open('x', encoding='utf-8') as fh:
                fh.write(output)
        except OSError as exc:
            p.error(str(exc))
    else:
        sys.stdout.write(output)


if __name__ == '__main__':
    main()

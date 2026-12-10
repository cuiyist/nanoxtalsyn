"""Lossless, path-scoped storage of the generated Data page's documented-pairs table."""
from base64 import b64encode
import gzip
from hashlib import sha256
from html import escape, unescape
from html.parser import HTMLParser
import re

from pages_release_downloads import require


NAME = 'dataset.html'
LIMIT = 3_100_000
LOADER = 'compact-dataset-table.mjs'
LOADER_HTML = b'<script type="module" src="compact-dataset-table.mjs?v=1"></script>'
ANCHOR = b'<details class="pair-row-browser">'
MARKER = b'<tbody data-compact-pair-table="1"'
FALLBACK = re.compile(rb'<a class="data-download" href="([^"<>]+)">Download all counted pairs and source locators')
ARCHIVE = re.compile(r'https://github\.com/cuiyist/nanoxtalsyn-site/releases/download/data-[a-f0-9]{40}/recipe-structure-pairs-and-training-exports\.zip')
RECORD = re.compile(r'records/[a-z0-9][a-z0-9_.-]*\.html')


class PairTable(HTMLParser):
    """Only fully balanced stock rows, and only ordinary canonical record links."""
    permitted = {'': {'tr'}, 'tr': {'td'}, 'td': {'a', 'small'}, 'a': set(), 'small': set()}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.rows = self.links = 0

    def handle_starttag(self, tag, attrs):
        require(tag in self.permitted[self.stack[-1] if self.stack else ''], 'Unexpected pair-table markup')
        if tag == 'a':
            require(len(attrs) == 1 and attrs[0][0] == 'href' and isinstance(attrs[0][1], str) and
                    RECORD.fullmatch(attrs[0][1]), 'Pair table must link to an existing canonical record URL')
            self.links += 1
        else:
            require(not attrs, 'Unexpected pair-table attribute')
        if tag == 'tr':
            self.rows += 1
        self.stack.append(tag)

    def handle_endtag(self, tag):
        require(self.stack and self.stack.pop() == tag, 'Unbalanced pair-table markup')

    def handle_data(self, data):
        require(not data.strip() or self.stack and self.stack[-1] in ('td','small','a'), 'Unexpected naked pair-table text')

    def handle_comment(self, data):
        require(False, 'Unexpected comment in pair-table transport')

    def handle_decl(self, decl):
        require(False, 'Unexpected declaration in pair-table transport')

    def handle_startendtag(self, tag, attrs):
        require(False, 'Unexpected self-closing pair-table markup')

    def handle_pi(self, data):
        require(False, 'Unexpected processing instruction in pair-table transport')


def project(raw, files):
    """Pack the table after native release-link generation; nothing else changes."""
    require(LOADER in files and raw.count(ANCHOR) == 1 and raw.count(b'</body>') == 1 and
            MARKER not in raw and LOADER_HTML not in raw, 'Ambiguous generated Data page table or missing loader')
    choice = FALLBACK.findall(raw)
    require(len(choice) == 1, 'Require the exact already-pinned pairs download for no-script use')
    original_href = unescape(choice[0].decode('ascii'))
    require(ARCHIVE.fullmatch(original_href), 'The exact fixed-release archive must exist before table compaction')
    start = raw.index(b'<tbody>', raw.index(ANCHOR)); middle = start + len(b'<tbody>')
    end = raw.index(b'</tbody>', middle)
    body = raw[middle:end]
    require(0 < len(body) < LIMIT, 'Generated table requires its documented output bound')
    table = PairTable(); table.feed(body.decode('utf-8', 'strict')); table.close()
    require(not table.stack and 1 <= table.rows <= 10000 and table.links == table.rows, 'One canonical route is required for every generated pair')
    packed = b64encode(gzip.compress(body, compresslevel=9, mtime=0))
    require(len(packed)<len(body), 'A real reduction is required')
    header = (MARKER + f' data-length="{len(body)}" data-count="{table.rows}" data-sha256="{sha256(body).hexdigest()}"'.encode() +
              b'><tr><td colspan="4"><span role="status"></span>'
              b'<noscript>The inline pair table needs JavaScript. <a href="'+escape(original_href,quote=True).encode()+
              b'">Download the complete synthesis pairs and source links</a>.</noscript>'
              b'<script type="application/octet-stream">')
    compact = raw[:start] + header + packed + b'</script></td></tr>' + raw[end:]
    compact = compact.replace(b'</body>', LOADER_HTML+b'</body>',1)
    return compact, {'rows':table.rows,'bytes_saved':len(raw)-len(compact),'original_sha256':sha256(raw).hexdigest()}

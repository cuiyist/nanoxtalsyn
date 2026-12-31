"""Pack only two generated Inventory table bodies, preserving every row and href."""
from base64 import b64encode
import gzip
from hashlib import sha256
from html.parser import HTMLParser
import re

from pages_release_downloads import require

NAME = 'inventory.html'
LOADER = 'compact-inventory-tables.mjs'
MODULE = b'<script type="module" src="compact-inventory-tables.mjs?v=1"></script>'
ANCHORS = (b'<h2>Published material systems</h2>', b'<h2>Contributing papers</h2>')
BOUNDS = (200_000, 1_600_000)
MARKER = b'data-compact-inventory-table='
RAW = b'href="data/inventory-summary.json"'
MATERIAL = re.compile(r'(?:cdse\.html|material\.html\?id=[a-z0-9][a-z0-9_.-]*)')
PAPER = re.compile(r'paper(?:-review)?\.html\?id=[A-Za-z0-9][A-Za-z0-9_.%+&=-]*')
# Older SICI DOIs may have entity-escaped angle brackets in the href. The
# literal HTTPS origin is fixed, and both parsers inspect the attribute value.
DOI = re.compile(r'https://doi\.org/10\.[0-9]{4,9}/[^\x00-\x20"\\]+', re.I)


class InventoryRows(HTMLParser):
    allowed = {'': {'tr'}, 'tr': {'td'}, 'td': {'a','small'}, 'small': {'a'}, 'a': set()}

    def __init__(self, slot):
        super().__init__(convert_charrefs=True)
        self.slot = slot
        self.stack = []
        self.row = None
        self.rows = 0

    def handle_starttag(self, tag, attrs):
        parent = self.stack[-1] if self.stack else ''
        require(tag in self.allowed[parent], 'Invalid generated Inventory row markup')
        if tag == 'tr':
            self.row = {'cells': 0, 'primary': 0, 'doi': 0}
        elif tag == 'td':
            self.row['cells'] += 1
        if tag == 'a':
            require(len(attrs)==1 and attrs[0][0]=='href' and isinstance(attrs[0][1],str), 'Invalid Inventory link attribute')
            href = attrs[0][1]
            if self.slot and parent == 'small' and DOI.fullmatch(href):
                self.row['doi'] += 1
            else:
                require(parent=='td' and (PAPER if self.slot else MATERIAL).fullmatch(href), 'Unexpected Inventory route')
                self.row['primary'] += 1
        else:
            require(not attrs, 'Unexpected Inventory markup attribute')
        self.stack.append(tag)

    def handle_endtag(self, tag):
        require(self.stack and self.stack.pop()==tag, 'Unbalanced Inventory row')
        if tag == 'tr':
            require(self.row=={'cells':(7 if self.slot else 4),'primary':1,'doi':self.slot}, 'Incomplete Inventory row')
            self.rows += 1

    def handle_data(self, value):
        require(not value.strip() or self.stack and self.stack[-1] in ('td','a','small'), 'Unexpected text outside Inventory cells')

    def handle_comment(self, value):
        require(False, 'Unexpected comment in Inventory rows')

    handle_decl = handle_pi = unknown_decl = handle_comment

    def handle_startendtag(self, tag, attrs):
        require(False, 'Unexpected standalone Inventory element')


# HTMLParser does not implement the browser's optional-end-tag rules. Expand
# only the exact all-decimal tail produced by build_inventory.count_cells for
# the strict row parser. The transported bytes, checksums and bounds stay native.
COUNT_TAILS = tuple(re.compile(rb'(?<=</td>)(?:<td>(?:0|[1-9][0-9]*)){' +
                               str(n).encode() + rb'}</td>(?=</tr>)') for n in (3, 6))


def checked_markup(body, slot):
    def explicit(match):
        cells = match[0].split(b'<td>')[1:]
        return b'<td>' + b'</td><td>'.join(cells)
    return COUNT_TAILS[slot].sub(explicit, body)


def project(raw, files):
    require(LOADER in files and raw.count(b'</body>')==raw.count(RAW)==1 and MARKER not in raw and MODULE not in raw,
            'Require exact existing Inventory and its direct JSON download')
    slots = []
    for slot, (anchor,cap) in enumerate(zip(ANCHORS,BOUNDS,strict=True)):
        require(raw.count(anchor)==1, 'Unexpected Inventory table headings')
        start=raw.index(b'<tbody>',raw.index(anchor)); end=raw.index(b'</tbody>',start)+len(b'</tbody>')
        require(not slots or slots[-1][1]<start, 'Overlapping Inventory table windows')
        body=raw[start+len(b'<tbody>'):end-len(b'</tbody>')]
        require(0<len(body)<cap, 'Inventory table exceeds its separate native size bound')
        parser=InventoryRows(slot); parser.feed(checked_markup(body,slot).decode('utf-8','strict')); parser.close()
        require(not parser.stack and 1<=parser.rows<=10_000, 'Incomplete Inventory table')
        packed=b64encode(gzip.compress(body,compresslevel=9,mtime=0))
        head=(f'<tbody data-compact-inventory-table="{slot}" data-length="{len(body)}" data-count="{parser.rows}" '
              f'data-sha256="{sha256(body).hexdigest()}"><tr><td colspan="{7 if slot else 4}"><span role="status"></span>'
              '<noscript>The inline list needs JavaScript. <a href="data/inventory-summary.json">'
              'Open the complete inventory JSON</a>.</noscript><script type="application/octet-stream">').encode()
        slots.append((start,end,head+packed+b'</script></td></tr></tbody>',parser.rows))
    result=raw
    for start,end,marked,_ in reversed(slots):
        result=result[:start]+marked+result[end:]
    result=result.replace(b'</body>',MODULE+b'</body>',1)
    require(len(result)<len(raw),'Expected actual Inventory reduction')
    return result,{'rows':[v[3] for v in slots],'bytes_saved':len(raw)-len(result),'original_sha256':sha256(raw).hexdigest()}

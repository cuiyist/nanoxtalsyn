"""Verify every admitted figure mirror file anonymously with bounded pacing."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import re
import time
from urllib.parse import quote

from pages_budget import MAX_SITE_BYTES
from release_batch import _live_hash_check


MIRROR = 'https://cuiyist.github.io/nanoxtalsyn2/'
MIRROR3 = 'https://cuiyist.github.io/nanoxtalsyn3/'
MIRRORS={'mattersyn2':MIRROR,'mattersyn3':MIRROR3}
CAP = 125_000_000
FIGURE = re.compile(r'assets/paper-reviews/(?:[A-Za-z0-9_-][A-Za-z0-9._-]*/)+[A-Za-z0-9_-][A-Za-z0-9._-]*\.(?:webp|avif|svg|png)')


def inventory_digest(rows):
    return sha256(json.dumps(rows,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def verification_groups(rows, limit=CAP):
    """Partition complete coverage without raising the per-receipt byte limit."""
    if not isinstance(rows,dict) or not rows or not 0<limit<=CAP:
        raise ValueError('Invalid mirror inventory or verification limit')
    groups, collecting, size, measured = [], [], 0, 0
    for path,row in sorted(rows.items()):
        if (path not in {'index.html','.nojekyll'} and not FIGURE.fullmatch(path) or
                set(row)!={'bytes','sha256'} or type(row['bytes']) is not int or not 0<=row['bytes']<=limit or
                not re.fullmatch('[a-f0-9]{64}',row['sha256'])):
            raise ValueError('Mirror verification inventory has an unsafe or oversized entry')
        if collecting and size+row['bytes']>limit:
            groups.append((collecting,size))
            collecting,size=[],0
        collecting.append(path)
        size+=row['bytes']
        measured+=row['bytes']
    if not 0<measured<=MAX_SITE_BYTES or not {'index.html','.nojekyll'}<=rows.keys():
        raise ValueError('Mirror published inventory is not a budgeted Pages site')
    groups.append((collecting,size))
    return groups


def verify_mirror_inventory(rows, *, site_commit, source_commit, mirror_repo='mattersyn2', opener=None, sleep=time.sleep,
                            on_group=None):
    """Return per-group exact anonymous receipts; no write or release authority."""
    if any(not re.fullmatch('[a-f0-9]{40}',v) for v in (source_commit,site_commit)):
        raise ValueError('Require the exact mirror and source commit identities')
    if mirror_repo not in MIRRORS:
        raise ValueError('Require a separately authorized exact figure mirror')
    address=MIRRORS[mirror_repo]
    groups=verification_groups(rows)
    if opener is None:
        from io import BytesIO
        from pathlib import Path
        import sys
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ci'))
        from brand_name_scan import PacedAnonymousFetch
        fetch=PacedAnonymousFetch(initial_rps=4,throttled_rps=2)
        from urllib.parse import unquote,urlsplit

        def opener(request,timeout):
            del timeout
            path=unquote(urlsplit(request.full_url).path.removeprefix(urlsplit(address).path))
            return BytesIO(fetch(request.full_url,rows[path]['bytes']))

    def check(path):
        url=address+quote(path,safe='/')+'?release='+site_commit
        good, details=_live_hash_check(url,rows[path]['sha256'],opener,sleep)
        return path,good,details

    results = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        for ordinal,(paths,bytes_) in enumerate(groups,1):
            checks=list(pool.map(check,paths))
            results.append({'bytes':bytes_,'files':len(checks),'passed':all(r[1] for r in checks),
                            'checked_scope_sha256':sha256(('\n'.join(paths)+'\n').encode('utf-8')).hexdigest(),
                            'mismatched':[{'path':k,'details':d} for k,ok,d in checks if not ok]})
            if on_group is not None:on_group(ordinal,len(groups),results[-1])
    return {'schema':'nanoxtalsyn-figure-mirror-verification/1','mirror_commit':site_commit,
            **({'mirror_repo':mirror_repo,'mirror_url':address} if mirror_repo!='mattersyn2' else {}),
            'source_commit':source_commit,'checked_files':sum(x['files'] for x in results),
            'checked_bytes':sum(x['bytes'] for x in results),'passed':all(x['passed'] for x in results),
            'inventory_sha256':inventory_digest(rows),'groups':results,'anonymous':True}

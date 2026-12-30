"""Offline G preregistration and reconstruction of earlier exclusions."""
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import sys
HERE = Path(__file__).resolve().parent
BENCH = next(p/'benchmarks' for p in HERE.parents if (p/'benchmarks/repository/sampling/verify.py').is_file())
ABC = BENCH/'repository/sampling'
sys.path.insert(0,str(ABC))
import verify, screen
if not __debug__: raise RuntimeError("Assertions must be enabled.")

def utc():
    return dt.datetime.now(dt.UTC).strftime('%Y-%m-%dT%H:%M:%SZ')

def read(name):
    return json.loads((HERE / name).read_bytes())

def hashfile(name):
    return hashlib.sha256((HERE / name).read_bytes()).hexdigest()

def write(name, obj, mode='x'):
    with (HERE/name).open(mode,encoding='utf-8') as target:
        json.dump(obj,target,indent=2,ensure_ascii=False,allow_nan=False)
        target.write('\n')

def reconstruct(stamp):
    groups = verify.verify()
    index = verify.read('prior.json')
    ids, hashes = verify.prior(index)
    hashes.update(index['replication']['additional_report_sha256'])
    def bind(folder, names):
        return {name: hashfile(folder/name) for name in names}
    pinned = {'sealed_at':stamp, 'plan':bind(HERE,['protocol.md','repositories.json','preregister.py']),
              'prior':bind(ABC,['prior.json','manifest.json','verify.py','screen.py','freeze.json'])}
    for name,key in [('sampling','D'),('oracle','E'),('precise','F')]:
        folder = BENCH/'followup'/name
        lock = read(folder/'freeze.json')
        pinned[name] = bind(folder,['manifest.json','precommit.json','freeze.json'])
        assert all(lock['sha256'][f]==pinned[name][f] for f in ('manifest.json','precommit.json'))
        groups[key]=read(folder/'manifest.json')
        assert groups[key]['group']==key and groups[key]['cutoff']==verify.CUTOFF
    repo_ids=set()
    for group in groups.values():
        assert group['selected_at'] < stamp
        repo_ids.update(r['repository_id'] for r in group['repositories'])
        for row in group['rows']:
            ids.add((row['repo'],row['number']))
            hashes.add(row['sha256'])
    pool={'identities':sorted(ids),'fingerprints':sorted(hashes),'previous_repository_ids':sorted(repo_ids)}
    pinned['prior_exclusions']={name:len(v) for name,v in pool.items()} | {'sha256':verify.digest(pool)}
    repos = read('repositories.json')
    assert len(repos)==len({r.lower() for r in repos})==36
    assert all(re.fullmatch(verify.SLUG,r.lower()) for r in repos)
    return pinned,ids,hashes,repo_ids

def check():
    lock=read('precommit.json')
    pinned,*pool=reconstruct(lock['sealed_at'])
    assert pinned==lock
    return pool

if __name__=='__main__':
    lock=HERE/'precommit.json'
    if not lock.exists():
        write(lock,reconstruct(utc())[0])
    check()
    print(hashfile(lock))

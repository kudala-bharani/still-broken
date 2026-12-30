"""Offline integrity and sample audit. Supply --private for local evidence checks.

Run under CPython -IBS. Only trusted local sampling code is imported.
No report or repository content is printed, imported or executed.
"""
import argparse
from collections import Counter
from pathlib import Path, PurePosixPath
import re
import sys

if not __debug__:
    raise RuntimeError('Enable Python assertions for the sample audit.')
sys.path.insert(0, str(Path(__file__).resolve().parent))
from preregister import HERE, check, hashfile, read, screen, verify

HEX = re.compile('[a-f0-9]{64}')
OID = re.compile('[a-f0-9]{40}')
GROUP = 'G'
TARGET = 24
QUOTA = 2
WINDOW = 100
META = {
    'schema': 1, 'group': GROUP, 'unit': 'linked_issue_with_literal_input_and_exact_transformation_expectation',
    'cutoff': verify.CUTOFF, 'cutoff_inclusive': False, 'sort': 'merged desc, number desc',
    'source_sort_key': 'pull_request', 'page_size': WINDOW, 'max_pull_requests_per_repository': WINDOW,
    'quota_per_repository': QUOTA, 'target': TARGET,
}
NEUTRAL = {'protocol.md','repositories.json','preregister.py','precommit.json','manifest.json','bases.json','method.md','audit.py'}
REASONS = {'no_input','no_expectation','setup','ambiguous','scope','unrelated','no_assertion','no_implementation',
           'omitted','inaccessible','after_fix','duplicate','not_failure','new','prior_id','not_issue','not_earlier',
           'excluded','prior_text','selected'}
PROOF = ['graphql_issue','rest_issue','pr_reference','first_parent','pr_diff','merged_diff','base_and_merged_hunks','coordinates']

def valid_path(path):
    return (isinstance(path,str) and re.fullmatch(r'[A-Za-z0-9_./-]{1,400}',path)
            and not PurePosixPath(path).is_absolute() and '..' not in path and str(PurePosixPath(path))==path)

def stamp(value):
    verify.utc(value)
    return value

def key(code):
    assert re.fullmatch(r'[1-9][0-9]*\.[1-9][0-9]*\.[1-9][0-9]*',code)
    return tuple(map(int,code.split('.')))

def integer(value):
    return type(value)==int and value>0

def verify_window(i, record, begin):
    w=read('private/window%02d.json'%i)
    assert w['input']==read('repositories.json')[i-1]
    assert all(w[k]==record[k] for k in ('repo','canonical','repository_id'))
    assert begin<=stamp(w['read_at'])
    rows=[]
    for j,page in enumerate(w['pages']):
        assert type(page['has_next'])==bool and len(page['meta'])<=100
        if j+1<len(w['pages']): assert page['has_next'] and len(page['meta'])==100
        rows.extend(page['meta'])
    assert len(rows)==len(set(row[0] for row in rows))
    inversions=[j for j in range(1,len(rows)) if rows[j][1]>rows[j-1][1]]
    assert inversions==w.get('inversions',[])
    ranked=[]
    for n,updated,merged,created in rows:
        assert integer(n) and stamp(created)<=stamp(updated)
        if merged:
            assert created<=stamp(merged)<=updated
            if merged<verify.CUTOFF:
                ranked.append((merged,n,created))
    ranked.sort(reverse=True)
    ranked=ranked[:WINDOW]
    if w['boundary']=='strict':
        assert w['pages'][-1]['has_next'] and len(ranked)==WINDOW and rows[-1][1]<ranked[-1][0]
        if inversions:
            evidence=w['exhaustive_search']
            assert len(evidence)==len({r[1] for r in evidence})
            proof=sorted(((stamp(m),n) for m,n in evidence if m<verify.CUTOFF),reverse=True)
            assert proof[:WINDOW]==[t[:2] for t in ranked]
    else:
        assert w['boundary']=='exhausted' and w['pages'][-1]['has_next'] is False
    assert [(r['merged'],r['pr'],r['created']) for r in w['window']]==ranked
    assert len(ranked)==record['returned']
    for rank in w['window']:
        refs=rank['refs']
        if refs is not None: assert len(refs)==len(set(refs)) and all(map(integer,refs))
    return w

def verify_neutral(manifest,bases,lock):
    ids,hashes,_=check()
    repo_ids=set()
    plan=read('precommit.json')
    start=stamp(plan['sealed_at'])
    assert verify.CUTOFF<start<=stamp(manifest['selected_at'])<=stamp(lock['sealed_at'])
    assert set(manifest)==set(META)|{'selected','shortfall','withheld','earliest_issue','latest_issue','selected_at','repositories','rows'}
    assert all(manifest[k]==v for k,v in META.items()) and manifest['cutoff_inclusive'] is False
    rows=manifest['rows']
    assert len(rows)==manifest['selected']==len(bases)<=TARGET
    assert manifest['shortfall']==TARGET-len(rows) and manifest['withheld']==0
    assert manifest['earliest_issue']==min(r['created_at'] for r in rows)
    assert manifest['latest_issue']==max(r['created_at'] for r in rows)
    repos=manifest['repositories']
    assert len(repos)==len(read('repositories.json'))==36
    assert [r['repo'] for r in repos]==[r.lower() for r in read('repositories.json')]
    assert sum(r['returned'] for r in repos)==3384 and sum(r['screened'] for r in repos)==3107
    assert len(rows)==16 and sum(r['selected']>0 for r in repos)==10
    assert sum(r['selected']==QUOTA for r in repos)==6
    assert len(set(item['repo'] for item in repos))==len(repos)
    used=0
    for i,r in enumerate(repos,1):
        assert set(r)=={'repo','canonical','repository_id','returned','screened','selected','withheld','shortfall'}
        repo=r['repo']; n=r['selected']
        assert re.fullmatch(verify.SLUG,repo) and r['canonical'].lower()==repo
        assert integer(r['repository_id']) and r['repository_id'] not in repo_ids
        repo_ids.add(r['repository_id'])
        assert type(n)==int and 0<=n<=min(QUOTA,TARGET-used)
        assert r['shortfall']==QUOTA-n and r['withheld']==0
        assert n<=r['screened']<=r['returned']<=WINDOW
        if used==TARGET: assert r['screened']==0
        elif n<QUOTA and used+n<TARGET: assert r['screened']==r['returned']
        for pos in range(used,used+n):
            row=rows[pos]; base=bases[pos]
            assert set(row)==verify.FIELDS and row['skip'] is False and row['repo']==repo
            assert integer(row['number']) and stamp(row['created_at'])<verify.CUTOFF
            assert row['url']==f"https://github.com/{r['canonical']}/issues/{row['number']}"
            identity=(repo,row['number'])
            assert identity not in ids and HEX.fullmatch(row['sha256']) and row['sha256'] not in hashes
            ids.add(identity); hashes.add(row['sha256'])
            assert set(base)=={'repo','number','base'} and identity==(base['repo'],base['number']) and OID.fullmatch(base['base'])
        used+=n
    assert used==len(rows)
    return start

def verify_private(m,bases,begin,stop):
    import api
    raw,labels,accepted,confirmed=[read('private/'+s+'.json') for s in ('runtime','labels','selection','confirmed')]
    statuses=read('private/status.json')
    eligibility=read('private/eligible.json')
    assert len(raw)==len(labels)==len(accepted)==len(confirmed)==m['selected']
    assert verify.compare(m['rows'],raw)==len(raw)
    windows={i:verify_window(i,r,begin) for i,r in enumerate(m['repositories'],1)}
    keys=[a['key'] for a in accepted]
    assert keys==sorted(set(keys),key=key)==[k for k in eligibility if statuses[k]['reason']=='selected']
    for idx,e in eligibility.items():
        assert idx in statuses and HEX.fullmatch(e['sha256'])
        assert e['kind'] in {'output','exception','value','assertion','roundtrip'}
        assert begin<=stamp(e['at'])<=stamp(statuses[idx]['time'])
        assert all(e[k] and all(map(integer,e[k])) for k in ('input','expectation'))
    assert [r['key'] for r in confirmed]==keys
    checked=[]
    selected=[]
    for i,record in enumerate(m['repositories'],1):
        count=0
        for j,pr in enumerate(windows[i]['window'][:record['screened']],1):
            assert count<QUOTA and len(selected)<TARGET
            for k,n in enumerate(pr['refs'] or [],1):
                idx=f'{i}.{j}.{k}'
                checked.append(idx)
                record_status=statuses[idx]
                assert set(record_status)=={'reason','time'} and begin<=stamp(record_status['time'])<=m['selected_at']
                assert record_status['reason'] in REASONS
                if record_status['reason']=='selected':
                    selected.append(idx);count+=1;break
        assert count==record['selected']
    assert checked==list(statuses) and selected==keys
    assert len(checked)==578 and len(eligibility)==30
    prefix=[pr for i,r in enumerate(m['repositories'],1) for pr in windows[i]['window'][:r['screened']]]
    assert sum(pr['refs'] is None for pr in prefix)==417
    assert sum(pr['refs']==[] for pr in prefix)==2157
    assert sum(bool(pr['refs']) for pr in prefix)==533
    assert Counter(statuses[k]['reason'] for k in eligibility)=={
        'selected':16,'no_assertion':7,'no_implementation':3,'omitted':3,'inaccessible':1}
    assert sum(len(w['pages']) for w in windows.values())==74
    assert sum(len(page['meta']) for w in windows.values() for page in w['pages'])==6905
    assert sum(bool(w['inversions']) for w in windows.values())==8
    assert sum(bool(w['exhaustive_search']) for w in windows.values())==6
    assert list(eligibility)==[k for k in checked if k in eligibility]
    for row,base,report,label,case,proof in zip(m['rows'],bases,raw,labels,accepted,confirmed,strict=True):
        idx=case['key']
        i,j,k=key(idx)
        window=windows[i]
        pr=window['window'][j-1]
        evidence=eligibility[idx]
        assert set(report)=={'repo','number','created_at','title','body'}
        assert set(label)=={'repo','number','pr','base','merge','runtime','tests','assertions','context'}
        assert row['repo']==window['repo']==report['repo']==label['repo']
        assert row['number']==pr['refs'][k-1]==report['number']==label['number']
        assert row['created_at']==report['created_at']<pr['created']<=pr['merged']<verify.CUTOFF
        assert pr['pr']==label['pr'] and label['base']==base['base']!=label['merge'] and OID.fullmatch(label['merge'])
        text=screen.normalized(report['title'],report['body'])
        assert not api.forbidden(text)
        assert evidence['kind'] in {'output','exception','value','assertion','roundtrip'}
        assert evidence['sha256']==row['sha256']
        lines=text.splitlines()
        for name in ('input','expectation'):
            assert evidence[name] and all(integer(n) and n<=len(lines) and lines[n-1].strip() for n in evidence[name])
        assert begin<=stamp(window['read_at'])<=stamp(evidence['at'])<=stamp(case['at'])<=stamp(case['checked_at'])<=stamp(case['accepted'])<=m['selected_at']
        assert case['accepted']==statuses[idx]['time']<=stamp(proof['started'])<=stamp(proof['confirmed'])<=stop
        assert proof['confirmed_by']==PROOF and proof['report']==row['sha256']
        assert proof['raw']==verify.digest(report) and proof['label']==verify.digest(label)
        checks=case['checks']
        assert proof['static_checks']==verify.digest(checks)
        assert all(label[field] for field in ('runtime','tests','assertions'))
        roles=label['runtime']+label['tests']
        assert len(set(roles))==len(roles) and all(valid_path(path) and path.endswith('.py') for path in roles)
        assert set(label['runtime'])<=checks['hunks'].keys()
        assert all(path in label['tests'] for path,n in label['assertions'])
        coords=label['assertions']+label['context']
        assert all(valid_path(path) and integer(n) for path,n in coords)
        assert any(path in checks['hunks'] and path not in label['runtime'] for path,n in coords)
        assert [[path,n] for path,n,digest in checks['lines']]==coords
        assert all(HEX.fullmatch(digest) for path,n,digest in checks['lines'])
        for path,pair in checks['hunks'].items():
            assert valid_path(path) and HEX.fullmatch(pair['pr']) and HEX.fullmatch(pair['merged'])
            assert pair['new_lines']+pair['old_lines']>0
    return len(checked)

def audit(private=False):
    lock=read('freeze.json')
    frozen=lock['sha256']
    assert NEUTRAL<=frozen.keys()
    assert all(valid_path(k) and HEX.fullmatch(v) for k,v in frozen.items())
    names=frozen.keys() if private else NEUTRAL
    for name in names:
        assert (HERE/name).resolve().is_relative_to(HERE) and hashfile(name)==frozen[name]
    if private:
        assert set(frozen)=={str(path.relative_to(HERE)) for path in HERE.rglob('*') if path.is_file() and path.name!='freeze.json' and '__pycache__' not in path.parts}
    manifest=read('manifest.json')
    bases=read('bases.json')
    start=verify_neutral(manifest,bases,lock)
    if private: verify_private(manifest,bases,start,lock['sealed_at'])
    print('G',manifest['selected'],'selected,',sum(r['screened'] for r in manifest['repositories']),'PRs screened,',len(frozen) if private else len(NEUTRAL),'hashes verified.')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--private',action='store_true')
    audit(parser.parse_args().private)

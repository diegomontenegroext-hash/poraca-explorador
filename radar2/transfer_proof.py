"""Exact-version caption omission and lossless baseline projection.
No new table, role, task or storage service. Candidate only.
"""
import hashlib
import json
import sys
import unicodedata
from pathlib import Path
from transfer_compact import FIELDS, FULL_SQL, HASH_SQL, SELECTED_SQL, obj

PROOF_KEY = '_transfer_interpretation_proof_v1'
MAX_SEEDS_PER_RUN = 250
# All local executable and configuration inputs, not just advertised parser versions.
def configuration_digest(accounts, root=None):
    root = Path(root or Path(__file__).parent)
    manifest = [(p.name, hashlib.sha256(p.read_bytes()).hexdigest())
                for p in sorted(root.iterdir()) if p.is_file() and p.suffix in ('.py', '.json')]
    value = [manifest, accounts, sys.version, unicodedata.unidata_version]
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':')).encode()).hexdigest()

# PostgreSQL computes the digest over the exact JSONB projection, including text.
# Missing and JSON null remain distinct. No Python/SQL canonicalization assumption.
KEYS_SQL = ','.join("'%s'" % k for k in FIELDS)
INPUT_SQL = f"(SELECT coalesce(jsonb_object_agg(k,v),'{{}}'::jsonb) FROM jsonb_each(d.payload) AS j(k,v) WHERE k IN ({KEYS_SQL}))"
INPUT_HASH = f"encode(sha256(convert_to(({INPUT_SQL})::text,'UTF8')),'hex')"
# Static proof check is server-side. Dynamic identity is checked in Python.
META_SQL = f"""SELECT d.url AS storage_url, {HASH_SQL} AS payload_hash,
 CASE WHEN d.payload->'{PROOF_KEY}'->>'config'=$1
 AND d.payload->'{PROOF_KEY}'->>'input_hash'={INPUT_HASH}
 AND jsonb_typeof(d.payload->'text')='string' AND d.payload->>'url'=d.url
 THEN '1' ELSE '0' END AS certified,
 CASE WHEN d.payload->'{PROOF_KEY}'->>'identity'=d.payload->>'account_identity_fingerprint'
 THEN '=' ELSE d.payload->'{PROOF_KEY}'->>'identity' END AS proof_identity,
 CASE WHEN d.payload->'{PROOF_KEY}'->>'config'=$1
 AND d.payload->'{PROOF_KEY}'->>'input_hash'={INPUT_HASH}
 AND jsonb_typeof(d.payload->'text')='string' AND d.payload->>'url'=d.url
 THEN jsonb_build_array(d.payload->'profile_username',d.payload->'sha256',d.payload->'published_at',
 d.payload->'interpretation_version',d.payload->'account_identity_fingerprint') ELSE {INPUT_SQL} END AS payload
 FROM radar2.documents d WHERE d.payload->>'acquisition_method'='official_meta_api' ORDER BY d.url"""
# Input hash needed only when seeding a proof; full row hash checks snapshot coherence.
FULL_SELECTED_SQL = f"""SELECT d.url AS storage_url, {HASH_SQL} AS payload_hash,
 {INPUT_HASH} AS input_hash, d.payload FROM radar2.documents d
 WHERE d.payload->>'acquisition_method'='official_meta_api'
 AND d.url IN (SELECT jsonb_array_elements_text($1::jsonb)) ORDER BY d.url"""
# For unproven unchanged documents, calculate proof inputs server-side without
# sending the original twice. Guard both the entire payload and input digest.
SEED_HASH_SQL = f"""SELECT d.url AS storage_url,{HASH_SQL} AS payload_hash,{INPUT_HASH} AS input_hash
 FROM radar2.documents d WHERE d.payload->>'acquisition_method'='official_meta_api'
 AND d.url IN (SELECT jsonb_array_elements_text($1::jsonb)) ORDER BY d.url"""


def load_proven_corpus(conn, execute, requires, effective, fingerprint, identity_changed, accounts, prior, config):
    """Return previous inputs, selected full originals, proof seeds.
    Omit caption only with static proof + live identity; no inference on legacy.
    If a read differs, revert to the original complete read, without proof writes.
    """
    def legacy():
        docs = [obj(r['payload']) for r in execute(conn, FULL_SQL)['rows']]
        previous = {d['url']: d for d in docs}
        return previous, [d for d in docs if requires(d, accounts, previous.get(d['url']), prior.get(d['url'], []))], []
    rows = execute(conn, META_SQL, [config])['rows']
    previous, hashes, need_full, need_extra, seed = {}, {}, [], [], []
    def current_identity(d):
        fp = fingerprint(d.get('profile_username'))
        if isinstance(fp, str) and bool(fp) and not identity_changed(d,d,prior.get(d['url'],[])):
            return fp
        return None
    for row in rows:
        d = obj(row['payload']); u = row['storage_url']; h = row['payload_hash']
        if row['certified'] == '1':
            if not isinstance(d,list) or len(d)!=5: return legacy()
            # The SQL proof binds all original keys and URL equality. Only
            # previous.get() inputs are needed for unchanged/fresh decisions.
            # Missing and null are equivalent for these original predicates.
            d=dict(zip(('profile_username','sha256','published_at','interpretation_version','account_identity_fingerprint'),d),url=u)
        if not isinstance(d, dict) or not isinstance(u, str) or d.get('url') != u or u in previous or not isinstance(h, str) or len(h) != 64:
            return legacy()
        previous[u] = d; hashes[u] = h
        if row['certified'] == '1' and 'text' not in d:
            prior_identity=d.get('account_identity_fingerprint') if row['proof_identity']=='=' else row['proof_identity']
            live=current_identity(d)
            if live is not None and live == prior_identity and isinstance(d.get('interpretation_version'), str) and bool(d['interpretation_version']):
                continue
            need_full.append(u)  # identity changed or unavailable; evaluate exact original
        elif row['certified'] == '0':
            if requires(d, accounts, d, prior.get(u, [])):
                need_extra.append(u)
            elif len(seed) < MAX_SEEDS_PER_RUN and current_identity(d) is not None and isinstance(d.get('text'), str) and d.get('interpretation_version') == effective(d, accounts):
                seed.append(u)
        else:
            return legacy()
    full, seeds = {}, []
    for i in range(0, len(need_extra), 250):
        batch = need_extra[i:i+250]; found = set()
        for row in execute(conn, SELECTED_SQL, [json.dumps(batch, ensure_ascii=False)])['rows']:
            u = row['storage_url']; extra = obj(row['payload'])
            if u not in batch or u in found or row['payload_hash'] != hashes[u] or not isinstance(extra, dict) or set(extra).intersection(FIELDS):
                return legacy()
            found.add(u); full[u] = {**previous[u], **extra}
        if found != set(batch): return legacy()
    for i in range(0, len(need_full), 250):
        batch = need_full[i:i+250]; found = set()
        for row in execute(conn, FULL_SELECTED_SQL, [json.dumps(batch, ensure_ascii=False)])['rows']:
            u = row['storage_url']; d = obj(row['payload'])
            if u not in batch or u in found or row['payload_hash'] != hashes[u] or not isinstance(d, dict) or d.get('url') != u:
                return legacy()
            found.add(u); previous[u] = d
            if requires(d, accounts, d, prior.get(u, [])):
                full[u] = d
            elif len(seeds)+len(seed) < MAX_SEEDS_PER_RUN and current_identity(d) is not None and isinstance(d.get('text'), str) and d.get('interpretation_version') == effective(d, accounts):
                seeds.append({'url':u,'payload_hash':hashes[u],'input_hash':row['input_hash'],'config':config,'identity':current_identity(previous[u])})
        if found != set(batch): return legacy()
    # No caption transfer during the seed hash read; seed only a verified version.
    for i in range(0, len(seed), 250):
        batch = seed[i:i+250]; found = set()
        for row in execute(conn, SEED_HASH_SQL, [json.dumps(batch, ensure_ascii=False)])['rows']:
            u = row['storage_url']
            if u not in batch or u in found or row['payload_hash'] != hashes[u]: return legacy()
            found.add(u); seeds.append({'url':u,'payload_hash':hashes[u],'input_hash':row['input_hash'],'config':config,'identity':current_identity(previous[u])})
        if found != set(batch): return legacy()
    return previous, [full[u] for u in previous if u in full], seeds

# Compact evidence for every baseline consumer: reconciliation, caption/extract,
# account identity, known places, carry_forward, graph and source admission.
EVIDENCE_FIELDS = ('duplicate_of','interpretation_superseded_by','parser_version',
                   'source_document_sha256','account_context','entities','supporting_evidence','organizer')
BASELINE_SQL = """SELECT proposal_id,title,to_char(event_date,'YYYY-MM-DD') event_date,event_time,venue,document_url,
 CASE WHEN jsonb_typeof(evidence)='object' THEN
 (SELECT coalesce(jsonb_object_agg(k,v),'{}'::jsonb) FROM jsonb_each(evidence) AS j(k,v)
 WHERE k IN ('duplicate_of','interpretation_superseded_by','parser_version','source_document_sha256','account_context','entities','supporting_evidence','organizer'))
 ELSE evidence END AS evidence FROM radar2.proposals ORDER BY first_seen_at,proposal_id LIMIT 10000"""

def compact_baseline(conn, execute):
    return execute(conn, BASELINE_SQL)['rows']

# One disjoint CTE inside the existing persistence statement. Only derived
# metadata on unchanged originals; no timestamp, source, original hash, run ID,
# editorial field, or proposal mutation. A concurrent payload change fails closed.
PROOF_CTE = f"""proof_seed AS (
 UPDATE radar2.documents d SET payload=d.payload || jsonb_build_object('{PROOF_KEY}',
 jsonb_build_object('config',s->>'config','input_hash',s->>'input_hash','identity',s->>'identity'))
 FROM input CROSS JOIN LATERAL jsonb_array_elements(coalesce(j->'transfer_proof_seeds','[]'::jsonb)) s
 WHERE d.url=s->>'url' AND d.payload->>'acquisition_method'='official_meta_api'
 AND {HASH_SQL}=s->>'payload_hash' AND {INPUT_HASH}=s->>'input_hash'
 AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(j->'documents') x WHERE x->>'url'=d.url)
 RETURNING d.url
),"""

def mark_fresh(d, fingerprint, effective, accounts):
    if d.get('acquisition_method') != 'official_meta_api' or not isinstance(d.get('text'),str): return False
    fp = fingerprint(d.get('profile_username'))
    return (isinstance(d.get('text'), str)
            and isinstance(fp, str) and bool(fp) and d.get('account_identity_fingerprint') == fp
            and d.get('interpretation_version') == effective(d, accounts))

FRESH_ANCHOR = "(x->>'fetched_at')::timestamptz,r.run_id,x\n"
FRESH_HASH = INPUT_HASH.replace('d.payload','x')
FRESH_REPLACEMENT = f"""(x->>'fetched_at')::timestamptz,r.run_id,
 CASE WHEN x->>'url' IN (SELECT jsonb_array_elements_text(coalesce(j->'transfer_proof_fresh_urls','[]'::jsonb)))
 THEN x || jsonb_build_object('{PROOF_KEY}',jsonb_build_object('config',j->>'transfer_proof_config','input_hash',{FRESH_HASH},'identity',x->>'account_identity_fingerprint'))
 ELSE x END
"""

def extend_write_sql(sql):
    anchor='),p AS ('
    if sql.count(anchor)!=1 or sql.count(FRESH_ANCHOR)!=1: raise ValueError('EXACT_PERSISTENCE_ANCHOR_MISMATCH')
    return sql.replace(anchor,'),'+PROOF_CTE+'p AS (').replace(FRESH_ANCHOR,FRESH_REPLACEMENT)

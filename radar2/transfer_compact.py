"""Read compact exact interpretation inputs; recover omitted original fields only if needed.
No writes. Uses the existing role, tables and parameterized Neon executor.
"""
import json

# Transitive input of compound.effective_version / classify / curator and
# account_context.identity_changed at baseline 2aeeadbe. Keep missing vs null.
FIELDS = ('url','text','source','source_role','profile_username','sha256',
          'published_at','interpretation_version','account_identity_fingerprint')
FULL_SQL = "SELECT payload FROM radar2.documents WHERE payload->>'acquisition_method'='official_meta_api' ORDER BY url"
HASH_SQL = "encode(sha256(convert_to(d.payload::text,'UTF8')),'hex')"
COMPACT_SQL = f"""SELECT d.url AS storage_url, {HASH_SQL} AS payload_hash,
 CASE WHEN jsonb_typeof(d.payload)='object' THEN
 (SELECT coalesce(jsonb_object_agg(k,v),'{{}}'::jsonb) FROM jsonb_each(d.payload) AS j(k,v)
  WHERE k IN ('url','text','source','source_role','profile_username','sha256','published_at','interpretation_version','account_identity_fingerprint'))
 ELSE d.payload END AS payload
 FROM radar2.documents d WHERE d.payload->>'acquisition_method'='official_meta_api' ORDER BY d.url"""
SELECTED_SQL = f"""SELECT d.url AS storage_url, {HASH_SQL} AS payload_hash,
 d.payload-ARRAY['url','text','source','source_role','profile_username','sha256','published_at','interpretation_version','account_identity_fingerprint'] AS payload
 FROM radar2.documents d WHERE d.payload->>'acquisition_method'='official_meta_api'
 AND d.url IN (SELECT jsonb_array_elements_text($1::jsonb)) ORDER BY d.url"""

def obj(value):
    return json.loads(value) if isinstance(value,str) else value

def projection(value):
    return {k:value[k] for k in FIELDS if k in value}

def load_corpus(conn,execute,requires,accounts,prior):
    """Return previous metadata and exact full originals requiring interpretation.
    Fallback to old query on malformed identity/selection mismatch. No catch of
    transport errors, no speculative retries or change of failure semantics.
    """
    def legacy():
        docs=[obj(r['payload']) for r in execute(conn,FULL_SQL)['rows']]
        previous={d['url']:d for d in docs}
        return previous,[d for d in docs if requires(d,accounts,previous.get(d['url']),prior.get(d['url'],[]))]
    rows=execute(conn,COMPACT_SQL)['rows']
    previous={};hashes={}
    for row in rows:
        d=obj(row['payload']);h=row['payload_hash']
        if not isinstance(d,dict) or not isinstance(d.get('url'),str) or d['url']!=row['storage_url'] or d['url'] in previous or not isinstance(h,str) or len(h)!=64:
            return legacy()
        previous[d['url']]=d;hashes[d['url']]=h
    selected=[u for u,d in previous.items() if requires(d,accounts,d,prior.get(u,[]))]
    if not selected:return previous,[]
    full={}
    # Bound request size without changing ORDER BY from the compact snapshot.
    # Same SQL-side SHA-256 over complete JSONB in both reads prevents mixing
    # revisions; the second read transfers only fields omitted from the first.
    for i in range(0,len(selected),250):
        batch=selected[i:i+250]
        for row in execute(conn,SELECTED_SQL,[json.dumps(batch,ensure_ascii=False)])['rows']:
            extra=obj(row['payload']);u=row['storage_url']
            if not isinstance(extra,dict) or u not in batch or u in full or set(extra).intersection(FIELDS) or row['payload_hash']!=hashes[u]:
                return legacy()
            full[u]={**previous[u],**extra}
        if any(u not in full for u in batch):return legacy()
    return previous,[full[u] for u in selected]

# Only source_hints (rotation.py:180–201) consumes this second FULL read.
# Preserve the original ordering/limit before any client-side decisions.
ADMISSION_SQL = """SELECT to_char(event_date,'YYYY-MM-DD') AS event_date,venue,document_url,
 CASE WHEN jsonb_typeof(evidence)='object' THEN
  (SELECT coalesce(jsonb_object_agg(k,v),'{}'::jsonb) FROM jsonb_each(evidence) AS j(k,v) WHERE k='entities')
 ELSE evidence END AS evidence
 FROM radar2.proposals ORDER BY first_seen_at,proposal_id LIMIT 10000"""
def admission_baseline(conn,execute):
    return execute(conn,ADMISSION_SQL)['rows']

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
SELECTED_SQL = f"""SELECT d.url AS storage_url, {HASH_SQL} AS payload_hash,
 d.payload-ARRAY['url','text','source','source_role','profile_username','sha256','published_at','interpretation_version','account_identity_fingerprint'] AS payload
 FROM radar2.documents d WHERE d.payload->>'acquisition_method'='official_meta_api'
 AND d.url IN (SELECT jsonb_array_elements_text($1::jsonb)) ORDER BY d.url"""

def obj(value):
    return json.loads(value) if isinstance(value,str) else value

# Only source_hints (rotation.py:180–201) consumes this second FULL read.
# Preserve the original ordering/limit before any client-side decisions.
ADMISSION_SQL = """SELECT to_char(event_date,'YYYY-MM-DD') AS event_date,venue,document_url,
 CASE WHEN jsonb_typeof(evidence)='object' THEN
  (SELECT coalesce(jsonb_object_agg(k,v),'{}'::jsonb) FROM jsonb_each(evidence) AS j(k,v) WHERE k='entities')
 ELSE evidence END AS evidence
 FROM radar2.proposals ORDER BY first_seen_at,proposal_id LIMIT 10000"""
def admission_baseline(conn,execute):
    return execute(conn,ADMISSION_SQL)['rows']

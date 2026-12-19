import os,re,json,urllib.request as u,urllib.parse as p,urllib.error as e,datetime as dt,sys
class Direct(u.HTTPRedirectHandler):
 def redirect_request(self,*args):return None
op=u.build_opener(Direct)
own,token,v,exp=[os.environ.get(k,'') for k in ('META_IG_USER_ID','META_ACCESS_TOKEN','META_GRAPH_VERSION','EXP')]
if not (own.isdigit() and token and re.fullmatch(r'v[0-9]+[.][0-9]+',v)):sys.exit('configuration missing')
if exp.isdigit() and int(exp)<dt.datetime.now().timestamp():sys.exit('expiry reached')
calls=0
def graph(fields):
 global calls
 calls+=1
 print('graph',calls,v,flush=True)
 req=u.Request('https://graph.facebook.com/'+v+'/'+own+'?'+p.urlencode({'fields':fields}),headers={'Authorization':'Bearer '+token})
 try:
  with op.open(req,timeout=20) as r:
   data=json.load(r)
   usage=[]
   def walk(x):
    if isinstance(x,list):
     for y in x:walk(y)
    if isinstance(x,dict):
     for k,y in x.items():
      if k in ('call_count','total_time','total_cputime') and isinstance(y,(int,float)):usage.append(y)
      else:walk(y)
   for k in ('x-app-usage','x-business-use-case-usage'):walk(json.loads(r.headers.get(k,'{}')))
   print('usage max',max(usage,default=None))
   if not usage or max(usage)>=80:sys.exit('quota unavailable or high')
   return data
 except e.HTTPError as err:
  a=json.load(err).get('error',{})
  print('HTTP',err.code,[x for x in (a.get('code'),a.get('error_subcode')) if isinstance(x,int)])
  sys.exit('Graph refused')
def run():
 if graph('id').get('id')!=own:sys.exit('identity mismatch')
 n=0
 for name in ('escenario40','teatroargentinopba'):
  data=graph('business_discovery.username('+name+'){media.limit(12){id,permalink,media_type,caption,timestamp,thumbnail_url,media_url}}')
  rows=data['business_discovery']['media']['data']
  print(name,len(rows))
  for m in rows:
   link=m.get('permalink','')
   if m.get('media_type')!='VIDEO' or not re.fullmatch(r'https://(www[.])?instagram[.]com/reel/[A-Za-z0-9_-]+/?',link):continue
   n+=1
   print(link,'caption',bool(m.get('caption')),'cover',bool(m.get('thumbnail_url')))
   url=m.get('media_url')
   if not url:print('media_url omitted')
   else:
    z=p.urlsplit(url)
    if z.scheme!='https' or not (z.hostname or '').endswith(('.cdninstagram.com','.fbcdn.net')) or z.username or z.port not in (None,443):sys.exit('destination refused')
    try:
     with op.open(url,timeout=35) as r:
      mime=r.headers.get_content_type()
      print('download',r.status,mime)
      if mime!='video/mp4':sys.exit('unexpected MIME')
      b=r.read(100000001)
      if len(b)>100000000 or len(b)!=int(r.headers.get('Content-Length',len(b))) or b[4:8]!=b'ftyp':sys.exit('size or container')
      with open('pg35b/input.mp4','xb') as f:f.write(b)
      print('bytes',len(b))
      return
    except e.HTTPError as err:print('CDN HTTP',err.code)
   if n>=3:return
 print('reels',n)
try:run()
except Exception as err:sys.exit(type(err).__name__)

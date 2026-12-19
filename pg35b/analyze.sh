set -eu
cd pg35b
mkdir temporary
cat > temporary/pub <<'KEY'
-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEArgY4xliwlxCJj4iy4m5X
Z7pv0ueyah7JtPp1AX9g80RSO3YFmSD2KaoUBRz/8WfXvl1giI0+JBDl0HcszkTJ
N9IDqg8Wy4BqlVhrPLbfv6x33+236g/GlPYJhmAmGgV99aaE/JdqGQ4zkh3hv0Ar
5ab02vSc8q+3WHv9AT9xFB4atAYs9epcH4kGk+Z45b2TkPWAHnu3VUcazcCegwtC
Fj++wvFAdaS6WiUPCGvdW/hfN+EAlXiGmiRRzZD+Nlc8APnkXIy0EJJjb0CAVdOI
1cFUHAUctng36jN5ihoMWkTrK+tIhT0P/+FRldIiTdl0mBCYdJjKe8J/OtmE0H5F
6wIDAQAB
-----END PUBLIC KEY-----
KEY
sudo apt-get update -qq >/dev/null
sudo apt-get install -y -qq ffmpeg tesseract-ocr-spa tesseract-ocr >/dev/null
ffprobe -v error -show_entries format=duration,size:stream=codec_type,width,height -of json input.mp4
ffmpeg -v error -xerror -i input.mp4 -map 0:v -map '0:a?' -f null -
echo decoded
python3 -m venv temporary/env
. temporary/env/bin/activate
pip -q install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip -q install openai-whisper 'transformers==4.49.0' pillow cryptography
python - <<'PY'
import subprocess as s, base64, os
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
key=serialization.load_pem_public_key(open('temporary/pub','rb').read())
def emit(x):
 k=os.urandom(32)
 h=hashes.SHA256()
 print('RESULT',base64.b64encode(key.encrypt(k,padding.OAEP(padding.MGF1(h),h,None))+AESGCM(k).encrypt(bytes(12),x.encode(),None)).decode(),flush=True)
d=float(s.check_output('ffprobe -v error -show_entries format=duration -of csv=p=0 input.mp4'.split()))
assert 0<d<=600
frames=[]
for i in range(8):
 f=f'temporary/{i}.jpg'
 s.run(['ffmpeg','-loglevel','error','-ss',str(d*(i+.4)/8),'-i','input.mp4','-frames:v','1',f],check=True)
 if os.path.isfile(f):
  frames.append(f)
  emit(str(i)+' '+s.check_output(['tesseract',f,'stdout','-l','spa'],stderr=s.DEVNULL).decode()[:700])
if s.check_output('ffprobe -v error -select_streams a -show_entries stream=index -of csv=p=0 input.mp4'.split()).strip():
 import whisper
 emit(whisper.load_model('small').transcribe('input.mp4',language='es',fp16=False)['text'][:6000])
from transformers import pipeline
p=pipeline('image-to-text',model='Salesforce/blip-image-captioning-base',device=-1)
for f in frames:
 emit(f+' '+p(f,max_new_tokens=35)[0]['generated_text'])
PY

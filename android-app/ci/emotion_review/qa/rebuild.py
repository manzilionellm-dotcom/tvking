import json,base64,shutil,sys
with open(sys.argv[1]) as f: spec=json.load(f)
with open(sys.argv[2],'rb') as src, open(sys.argv[3],'wb') as out:
    out.write(base64.b64decode(spec['header']))
    src.seek(spec['offset'])
    shutil.copyfileobj(src,out)

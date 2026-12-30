"""Run inside a clean checkout via python /path/to/smoke.py. Loopback only."""
import asyncio, json, os, shutil, socket, subprocess, sys, tempfile, threading, time
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from app.clients.llm import ChatMessage
from examples.builder_payload_demo import DemoLLM, PROMPT

class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        messages = [ChatMessage(**m) for m in body['messages']]
        answer = asyncio.run(DemoLLM().generate(messages))
        raw = json.dumps({'choices':[{'message':{'content':answer}}]}).encode()
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
    def log_message(self,*args):
        pass

def call(port, method, path, expected, body=None, key=None, attempts=None):
    conn=HTTPConnection('127.0.0.1',port,timeout=10)
    try:
        headers = {'Content-Type': 'application/json'}
        if key:
            headers['Idempotency-Key'] = key
        conn.request(method, path, None if body is None else json.dumps(body).encode(), headers)
        res=conn.getresponse()
        data=res.read()
        if attempts is not None:
            assert res.getheader("X-LLM-Attempts") == str(attempts)
        if res.status != expected:
            raise RuntimeError(f'{method} {path}: {res.status} expected {expected}')
        print(method,path,res.status,'attempts',res.getheader('X-LLM-Attempts','-'),flush=True)
        return json.loads(data) if 'application/json' in res.getheader('Content-Type','') else None
    finally:
        conn.close()

@contextmanager
def serve(folder, db, model=None):
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        port=s.getsockname()[1]
    env={k:v for k,v in os.environ.items() if not k.startswith(('PTA_','PYTHONPATH'))}
    env.update(PTA_CONVERSATION_DB_PATH=str(db),NO_PROXY='127.0.0.1,localhost')
    if model:
        env.update(PTA_LLM_MODEL='test',PTA_LLM_API_STYLE='chat_completions',
                   PTA_LLM_ENDPOINT=f'http://127.0.0.1:{model}/chat/completions')
    process=subprocess.Popen([sys.executable,'-m','uvicorn','main:app','--host','127.0.0.1','--port',str(port),'--log-level','error'],cwd=folder,env=env)
    try:
        for _ in range(160):
            if process.poll() is not None:
                raise RuntimeError('Uvicorn startup')
            try:
                with socket.create_connection(('127.0.0.1',port),timeout=.25):
                    break
            except OSError:
                time.sleep(.1)
        else:
            raise RuntimeError('Timeout')
        yield port
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(10)

if not __debug__:
    raise RuntimeError('Enable assertions')
with tempfile.TemporaryDirectory() as tmp, HTTPServer(('127.0.0.1',0),Model) as server:
    root=Path(tmp)
    shutil.copy2('main.py',root)
    shutil.copytree('app',root/'app',ignore=shutil.ignore_patterns('__pycache__'))
    db=root/'state'/'chat.sqlite'
    threading.Thread(target=server.serve_forever,daemon=True).start()
    spec='/openapi.json'
    post='/v1/agent-profiles'
    turn={'conversation_id':'test-ci','message':PROMPT}
    with serve(root,db) as p:
        print('Missing LLM configuration')
        schema=call(p,'GET',spec,200)
        print('OpenAPI paths',list(schema['paths']))
        call(p,'GET','/chat-lab',200)
        call(p,'GET','/api/agents',404)
        call(p,'GET','/health',200)
        call(p,'GET','/ready',503)
        call(p,'POST',post,503,turn)
    with serve(root,db,server.server_port) as p:
        print('HTTP stub for model')
        call(p,'GET','/ready',200)
        call(p,'POST',post,422,{})
        first=call(p,'POST',post,200,turn,key='crm-1',attempts=1)
        assert first['revision']==1 and first['status']=='needs_clarification' and first['builder_payload'] is None
    with serve(root,db,server.server_port) as p:
        print('After restart')
        assert call(p,'POST',post,200,turn,key='crm-1',attempts=0) == first
        call(p,'POST',post,409,dict(turn,message='Khác'),key='crm-1',attempts=0)
        second=call(p,'POST',post,200,dict(turn,message='CRM nội bộ VietinBank'))
        assert second['revision']==2 and second['status']=='ready'
        assert second['builder_payload']['tools']==['read_crm_revenue','export_excel']
    with serve(root,root/'main.py'/'bad.db',server.server_port) as p:
        print('Invalid database path')
        call(p,'GET','/ready',503)
        call(p,'POST',post,503,turn)
    server.shutdown()
print('PASS')

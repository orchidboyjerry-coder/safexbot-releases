"""One isolated Win x64 installation smoke; no Bot token or real customer data."""
import contextlib, hashlib, http.server, json, os, pathlib, socket, sqlite3, subprocess, tempfile, threading, time, urllib.parse, urllib.request, zipfile

stage=pathlib.Path(__file__).resolve().parents[1]
release=stage/'release'
manifest=json.loads((release/'latest.json').read_text(encoding='utf-8'))
assert manifest['version']=='0.7.11'
with zipfile.ZipFile(release/'approved-windows-x64.zip') as z:
    assert z.namelist()==['SafeXBot.exe']
    candidate=z.read('SafeXBot.exe')
sha=lambda b: hashlib.sha256(b).hexdigest()
assert len(candidate)==manifest['size'] and sha(candidate)==manifest['sha256']
base=pathlib.Path(tempfile.mkdtemp(prefix='SafeXBot-0711-isolated-',dir=os.environ['RUNNER_TEMP']))
exe=base/'SafeXBot.exe'
old_url='https://github.com/orchidboyjerry-coder/safexbot-releases/releases/download/v0.7.10/SafeXBot.exe'
old_digest='371fd36e5000cd2c16c7f154d7f53d92ffc0816b64f2af00113ed525fcdcffb6'
with urllib.request.urlopen(old_url,timeout=90) as r:
    old=r.read()
assert len(old)==8998400 and sha(old)==old_digest
exe.write_bytes(old)
data=base/'data'; data.mkdir(); db=data/'safex_bot.db'
state={'bad':False, 'download':0, 'manifest':0}
class Feed(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_GET(self):
        name=urllib.parse.urlsplit(self.path).path
        if name=='/latest.json':
            state['manifest']+=1
            m=dict(manifest,url=f'http://127.0.0.1:{self.server.server_port}/SafeXBot.exe')
            if state['bad']: m['sha256']='0'*64
            body=json.dumps(m).encode(); kind='application/json'
        elif name=='/SafeXBot.exe':
            state['download']+=1; body=candidate; kind='application/octet-stream'
        else:self.send_error(404);return
        self.send_response(200);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Feed)
threading.Thread(target=server.serve_forever,daemon=True).start()
with socket.socket() as s:
    s.bind(('127.0.0.1',0)); port=s.getsockname()[1]
web=f'http://127.0.0.1:{port}'
local=urllib.request.build_opener(urllib.request.ProxyHandler({}))
env=dict(os.environ,SAFEXBOT_DATA_DIR=str(data),SAFEXBOT_PORT=str(port),SAFEXBOT_UPDATE_MANIFEST_URL=f'http://127.0.0.1:{server.server_port}/latest.json',PYTHONUTF8='1',NO_PROXY='127.0.0.1,localhost')
for k in ['SAFEXBOT_UPDATE_ACCEPT','SAFEXBOT_PS_READY','SAFEXBOT_DISABLE_AUTO_UPDATE']:env.pop(k,None)
# These runners start from pwsh 7. Check the actual native Windows PowerShell
# commands against the old, already verified executable before starting the app.
# Launch the old desktop binary with normal Windows PowerShell module discovery;
# no module stub, altered installer, file replacement, or validation bypass.
ps=pathlib.Path(os.environ['SYSTEMROOT'])/'System32'/'WindowsPowerShell'/'v1.0'/'powershell.exe'
assert ps.exists()
probe=r"""$ErrorActionPreference='Stop'; $h=(Get-FileHash -LiteralPath $env:SAFEXBOT_PROBE_EXE -Algorithm SHA256).Hash.ToLowerInvariant(); $c=Get-Command Invoke-RestMethod -ErrorAction Stop; Write-Output ('PS_VERSION='+$PSVersionTable.PSVersion.ToString()); Write-Output ('SHA256='+$h); Write-Output ('HTTP_CMDLET='+$c.Name)"""
def native_probe(e):
    e=dict(e,SAFEXBOT_PROBE_EXE=str(exe))
    r=subprocess.run([str(ps),'-NoProfile','-NonInteractive','-Command',probe],env=e,capture_output=True,timeout=30,encoding='utf-8',errors='replace')
    return r.returncode,r.stdout,r.stderr
inherited_env=env.copy()
inherited_result=native_probe(inherited_env)
print('INHERITED_POWERSHELL_PROBE',inherited_result,flush=True)
for k in list(env):
    if k.casefold()=='psmodulepath':del env[k]
rc,stdout,stderr=native_probe(env)
print('NATIVE_POWERSHELL_PROBE',rc,stdout,stderr,flush=True)
assert rc==0 and ('SHA256='+old_digest) in stdout and 'HTTP_CMDLET=Invoke-RestMethod' in stdout, 'Native Windows PowerShell system commands unavailable; do not attempt replacement'
# Verify the exact embedded installer in the final candidate, rather than a
# locally rewritten script. This is a targeted regression for the two observed
# environment errors and does not install any artificial release binary.
head=b'\xef\xbb\xbfparam(\n    [int]$OldPid,'
tail=b'Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue\n'
assert candidate.count(head)==1 and candidate.count(tail)==1
script_bytes=candidate[candidate.index(head):candidate.index(tail)+len(tail)]
assert b'Get-Command Get-FileHash -ErrorAction Stop' in script_bytes
assert b'Get-Command Invoke-RestMethod -ErrorAction Stop' in script_bytes
guard_dir=base/'guard-probe';guard_dir.mkdir();guard_script=guard_dir/'installer.ps1';guard_script.write_bytes(script_bytes)
assert script_bytes.index(b'Get-Command Get-FileHash -ErrorAction Stop')<script_bytes.index(b'[System.IO.File]::WriteAllText($env:SAFEXBOT_PS_READY')
astcmd=r"""$t=$null;$e=$null;[void][System.Management.Automation.Language.Parser]::ParseFile($env:SAFEXBOT_PROBE_SCRIPT,[ref]$t,[ref]$e); Write-Output ('ERRORS='+$e.Count);if($e.Count){$e;exit 1}"""
a=subprocess.run([str(ps),'-NoProfile','-NonInteractive','-Command',astcmd],env=dict(env,SAFEXBOT_PROBE_SCRIPT=str(guard_script)),capture_output=True,timeout=25)
assert a.returncode==0 and b'ERRORS=0' in a.stdout, a.stdout+a.stderr
print('EMBEDDED_WINDOWS_INSTALLER_AST_PASS',flush=True)
if inherited_result[0]!=0:
    # The current test Python PID stays alive, so no copy could proceed even if
    # the installer failed to enforce its pre-handoff guard. All paths synthetic.
    guard_target=guard_dir/'SafeXBot.exe';guard_target.write_bytes(old)
    guard_new=guard_dir/'new.exe';guard_new.write_bytes(candidate)
    ready=guard_dir/'ready.txt'
    args=[str(ps),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(guard_script),'-OldPid',str(os.getpid()),'-NewExe',str(guard_new),'-TargetExe',str(guard_target),'-ExpectedVersion','0.7.11','-ExpectedSha256',manifest['sha256'],'-ExpectedSize',str(manifest['size'])]
    a=subprocess.run(args,env=dict(inherited_env,SAFEXBOT_PS_READY=str(ready)),capture_output=True,timeout=12)
    assert a.returncode==7 and not ready.exists() and sha(guard_target.read_bytes())==old_digest, (a.returncode,a.stdout,a.stderr)
    notes=list((guard_dir/'rollback').glob('update-*.log'))
    assert len(notes)==1 and 'native command unavailable' in notes[0].read_text(encoding='utf-8-sig',errors='replace')
    print('EMBEDDED_WINDOWS_GUARD_PASS: incompatible native command environment rejected before readiness, old executable untouched.',flush=True)
else:print('INHERITED_ENV_ALREADY_NATIVE: unavailable-command case not reproduced on this runner.',flush=True)
procs=[]; actual_pid=None

def http(path):
    with local.open(web+path,timeout=2) as r:
        assert r.status==200
        return r.read()
def health():
    h=json.loads(http('/api/health'))
    assert h['ok'] and h['db_ready'] and h['db_writable'] and h['port']==port
    return h

def until(label,fn,secs):
    end=time.monotonic()+secs; last=None
    while time.monotonic()<end:
        try:
            v=fn()
            if v:return v
        except (AssertionError,OSError,ValueError,sqlite3.Error) as e:last=str(e)
        time.sleep(.5)
    raise RuntimeError(f'{label} timeout, last={last}')
def version(v):
    h=health(); return h if h['version']==v else None

def start(disabled=False):
    e=env.copy()
    if disabled:e['SAFEXBOT_DISABLE_AUTO_UPDATE']='1'
    p=subprocess.Popen([str(exe)],cwd=base,env=e,creationflags=subprocess.CREATE_NO_WINDOW)
    procs.append(p)
    h=until('start 0.7.10',lambda:version('0.7.10'),35)
    assert h['pid']==p.pid
    print('Old version active:',h,flush=True)
    return p

def stop(p):
    if p.poll() is None:p.terminate();p.wait(timeout=15)
    until('old port release',lambda:port_closed(),15)
def port_closed():
    with socket.socket() as s:
        s.settimeout(.3)
        return s.connect_ex(('127.0.0.1',port))!=0

def read_rows():
    with contextlib.closing(sqlite3.connect(db,timeout=15)) as c:
        assert c.execute('PRAGMA integrity_check').fetchall()==[('ok',)]
        assert c.execute('PRAGMA foreign_key_check').fetchall()==[]
        assert c.execute("SELECT value FROM settings WHERE key='bot_token'").fetchone()[0]=='', 'No live token is permitted'
        custom=dict(c.execute("SELECT key,value FROM settings WHERE key IN ('min_deposit_amount','welcome_text')"))
        tables={t:c.execute('SELECT * FROM '+t+' ORDER BY 1').fetchall() for t in ['users','registered_members','deposit_orders','checkins']}
        assert all(tables.values())
        return custom,tables
try:
    p=start(disabled=True)
    stop(p)
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT value FROM settings WHERE key='bot_token'").fetchone()[0]==''
        c.execute("UPDATE settings SET value='321' WHERE key='min_deposit_amount'")
        c.execute("UPDATE settings SET value='isolated migration sample' WHERE key='welcome_text'")
        c.execute("INSERT INTO users(user_id,display_name,last_active_at) VALUES(90000001,'SYNTHETIC','2026-01-06 00:00:00')")
        c.execute("INSERT INTO registered_members(member_account,agent_code,real_name,deposit_total,is_deposited,updated_at) VALUES('QA0711','QAAG','SYNTHETIC',500,1,'2026-01-06 00:00:00')")
        c.execute("INSERT INTO deposit_orders(order_no,member_account,agent_code,deposit_type,pay_method,pay_type,amount,status,completed_at,completed_date_utc8,is_valid_channel) VALUES('QA0711ORD','QA0711','QAAG','在线充值','USDT','USDT',500,'支付成功','2026-01-06 00:00:00','2026-01-06',1)")
        c.execute("INSERT INTO checkins(checkin_date,member_account,user_id,group_id,agent_code,raw_trigger,verify_status,streak_days,reward_amount,tg_pushed,created_at) VALUES('2026-01-06','QA0711',90000001,-90000002,'QAAG','签到','pass',1,6,1,'2026-01-06 00:00:00')")
    # sqlite3.Connection.__exit__ commits but does not close the file handle.
    # Close the seeding connection explicitly on Windows before the real installer.
    c.close()
    baseline=read_rows()
    assert baseline[0]=={'min_deposit_amount':'321','welcome_text':'isolated migration sample'}
    state['bad']=True; before=state['download']; p=start()
    until('old updater tried download',lambda:state['download']>before,90)
    # Wait for a final verification failure logged by the real old updater.
    logfile=data/'logs'/'safexbot.log'
    def rejected():
        if not logfile.exists():return False
        s=logfile.read_text(encoding='utf-8',errors='replace')
        return 'SHA-256' in s and ('不匹配' in s or '不符' in s or '校验失败' in s or '校验未通过' in s)
    until('deterministic digest refusal',rejected,40)
    assert version('0.7.10')['pid']==p.pid and sha(exe.read_bytes())==old_digest and read_rows()==baseline
    assert not (base/'rollback').exists(), 'An invalid artifact must not initiate replacement'
    print('BAD_HASH_REFUSED: original process/version/file and synthetic business history retained.',flush=True)
    stop(p)
    state['bad']=False; before=state['download']; begin=time.monotonic(); p=start()
    h=until('actual Windows update + restart',lambda:version('0.7.11'),150)
    actual_pid=int(h['pid']); assert actual_pid!=p.pid and p.poll() is not None and state['download']>before
    until('installed process admitted local web',lambda:bool(http('/api/overview')),30)
    assert sha(exe.read_bytes())==manifest['sha256'] and exe.stat().st_size==manifest['size']
    assert read_rows()==baseline
    rb=base/'rollback'
    logs=list(rb.glob('update-*.log')); assert logs and any('HEALTHY:' in f.read_text(encoding='utf-8-sig',errors='replace') for f in logs)
    assert any(sha(f.read_bytes())==old_digest for f in rb.glob('SafeXBot-backup-*.exe'))
    assert list(rb.glob('safex_bot-preupdate-*.db'))
    assert any(f.read_text(encoding='utf-8-sig').strip()==str(actual_pid) for f in rb.glob('commit-*.txt'))
    print('WINDOWS_UPDATE_PASS',json.dumps(h),f'elapsed={time.monotonic()-begin:.1f}s',flush=True)
    print('Exact installed SHA256',manifest['sha256'],'bytes',manifest['size'],flush=True)
    print('Four seeded synthetic business tables preserved exactly, custom settings preserved, SQLite integrity and foreign keys OK, backup and accepted restart verified.',flush=True)
    # Independent cold restart of the exact installed binary verifies load and no data change.
    subprocess.run(['taskkill','/PID',str(actual_pid),'/F'],capture_output=True,check=True)
    actual_pid=None; until('release installed port',port_closed,15)
    precheck=state['manifest']; start_time=time.monotonic(); new=subprocess.Popen([str(exe)],cwd=base,env=env,creationflags=subprocess.CREATE_NO_WINDOW);procs.append(new)
    h2=until('cold restart new version',lambda:version('0.7.11'),30)
    assert h2['pid']==new.pid; actual_pid=new.pid
    until('new updater immediate check on restart',lambda:state['manifest']>precheck,20)
    assert sha(exe.read_bytes())==manifest['sha256'] and read_rows()==baseline
    print('WINDOWS_RELOAD_PASS',json.dumps(h2),f'first_manifest_check_within={time.monotonic()-start_time:.1f}s',flush=True)
except BaseException:
    # Retain precise failure evidence from the disposable instance; never print its admin claim code.
    print('WINDOWS_DIAGNOSTIC state',state,flush=True)
    try: print('WINDOWS_DIAGNOSTIC health',health(),flush=True)
    except Exception as e: print('WINDOWS_DIAGNOSTIC health unavailable',type(e).__name__,flush=True)
    try: print('WINDOWS_DIAGNOSTIC target SHA256',sha(exe.read_bytes()),'size',exe.stat().st_size,flush=True)
    except Exception as e: print('WINDOWS_DIAGNOSTIC target unavailable',type(e).__name__,flush=True)
    for f in sorted((base/'rollback').glob('update-*.log')):
        print('WINDOWS_DIAGNOSTIC installer',f.name,flush=True)
        print(f.read_text(encoding='utf-8-sig',errors='replace'),flush=True)
    for f in sorted((data/'logs').glob('safexbot.log*')):
        print('WINDOWS_DIAGNOSTIC runtime',f.name,flush=True)
        t=f.read_text(encoding='utf-8',errors='replace').splitlines()
        print('\n'.join(x for x in t[-100:] if '认主码' not in x and '/claim_admin' not in x),flush=True)
    try:print('WINDOWS_DIAGNOSTIC synthetic rows/settings integrity',read_rows()==baseline,flush=True)
    except Exception as e:print('WINDOWS_DIAGNOSTIC database unavailable',type(e).__name__,flush=True)
    raise
finally:
    # Only terminate known isolated test executable PIDs on the disposable runner.
    if actual_pid:subprocess.run(['taskkill','/PID',str(actual_pid),'/F'],capture_output=True)
    for p in procs:
        if p.poll() is None:p.terminate();p.wait(timeout=15)
    server.shutdown()

import os, pathlib, subprocess, json, time, shutil, shlex, concurrent.futures
ROOT=pathlib.Path.cwd()
E=pathlib.Path('~/.no-mistakes/evidence/01M8F3S89PY7DHF0BP2SKRTMWM')
D=ROOT/'.live-validation'
BASE_ENV=os.environ.copy()
for k in list(BASE_ENV):
    if k.startswith(('FM_', 'HERDR_', 'TASKS_AXI_', 'GIT_')) or k in ['TMUX','TERM_PROGRAM','CLAUDECODE','CODEX_THREAD_ID','CODEX_INTERNAL_ORIGINATOR_OVERRIDE']:
        BASE_ENV.pop(k,None)
BASE_ENV.update(GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1',GIT_AUTHOR_NAME='Live check',GIT_AUTHOR_EMAIL='live@example.invalid',GIT_COMMITTER_NAME='Live check',GIT_COMMITTER_EMAIL='live@example.invalid')

def run(args,env=None,cwd=ROOT,timeout=30):
    p=subprocess.run([str(a) for a in args],cwd=cwd,env=env or BASE_ENV,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=timeout)
    return p.returncode,p.stdout

def must(args,env=None,cwd=ROOT,timeout=30):
    rc,out=run(args,env,cwd,timeout)
    if rc: raise RuntimeError(f'{args}: rc={rc}\n{out}')
    return out.strip()

def init_case(name):
    case=D/name; case.mkdir(parents=True,exist_ok=True)
    home=case/'home'; must(['bash','bin/fm-lab-home.sh','create',home])
    project=case/'project'; project.mkdir()
    must(['git','init','-q','-b','main',project])
    (project/'result.txt').write_text('base\n')
    must(['git','-C',project,'add','.']); must(['git','-C',project,'commit','-qm','base'])
    env=BASE_ENV.copy(); env.update(FM_HOME=str(home),NM_HOME=str(case/'nm'),TREEHOUSE_ROOT=str(case/'pool'))
    (home/'config/backlog-backend').write_text('manual\n')
    return case,home,project,env

def merge_checks():
    transcript=[]
    def step(label,args,env,cwd=ROOT,expected=0):
        rc,out=run(args,env,cwd); transcript.append(f'\n$ {label}\n{out}exit={rc}\n')
        assert (rc==0)==(expected==0), (label,rc,out)
        return out
    case,home,project,env=init_case('merges')
    worker=case/'worker'; must(['git','-C',project,'worktree','add','-qb','fm/local-task',worker])
    meta=home/'state/local-task.meta'; status=home/'state/local-task.status'
    meta.write_text(f'kind=ship\nmode=local-only\nbranch=fm/local-task\nproject={project}\nworktree={worker}\nspawn_gen=live-1\n')
    step('FM_HOME=<disposable> bin/fm-brief.sh local-task project --mode local-only',['bash','bin/fm-brief.sh','local-task','project','--mode','local-only'],env)
    brief=(home/'data/local-task/brief.md').read_text(); at=brief.index('# Definition of done') if '# Definition of done' in brief else brief.index('This task ships **local-only**')
    (E/'generated-local-brief.txt').write_text(brief[at:])
    assert 'ready in branch fm/local-task at <head>' in brief
    def commit(text):
        (worker/'result.txt').write_text(text+'\n'); must(['git','-C',worker,'commit','-qam',text]); return must(['git','-C',worker,'rev-parse','HEAD'])
    def observed():
        return {'main':must(['git','-C',project,'rev-parse','HEAD']),'files':(project/'result.txt').read_text(),'clean':must(['git','-C',project,'status','--porcelain']),'metadata':meta.read_text()}
    def note(head=None):
        status.write_text('done: ready in branch fm/local-task'+(f' at {head}' if head else '')+'\n')
    def land(label,expected=0):
        return step(label,['bash','bin/fm-merge-local.sh','local-task'],env,expected=expected)
    def accept(line,expected=0):
        # Execute the same production acceptance boundary used by all done readers.
        cmd='. "$1/bin/fm-dod-lib.sh"; fm_dod_accept_ship_done ship local-only "$2" "$3" "$4" "$5/state" local-task "$5/state/local-task.meta"'
        return step('production shared done-reader acceptance: '+line,['bash','-c',cmd,'live',ROOT,worker,project,line,home],env,expected=expected)
    base=observed()['main']; x=commit('round X')
    note(); land('Direct approval of unnamed initial report',1); assert observed()['main']==base and 'local_done_head=' not in meta.read_text()
    note(x); land('Direct approval of named initial X without any reader')
    assert observed()['main']==x and observed()['files']=='round X\n' and 'local_done_head='+x in meta.read_text()
    transcript.append(json.dumps(observed(),indent=2))
    intermediate=commit('unreported intermediate')
    accept('done: ready in branch fm/local-task',1)
    assert 'local_done_head='+x in meta.read_text()
    z=commit('round Z'); note(z); land('Direct approval of named round Z after X landed, without reader')
    assert observed()['main']==z and observed()['files']=='round Z\n'
    y=commit('round Y'); accept('done: ready in branch fm/local-task at '+y)
    newer=commit('unapproved newer'); accept('done: ready in branch fm/local-task at '+newer,1)
    assert 'local_done_head='+y in meta.read_text(); note(newer); land('Direct replacement of unlanded Y refuses',1)
    assert observed()['main']==z
    note(y); land('Old named Y when worker HEAD is newer refuses',1)
    assert observed()['main']==z and 'local_done_head='+y in meta.read_text()
    must(['git','-C',worker,'reset','--hard',y]); note(y); land('Restoring approved Y lands exactly Y')
    assert observed()['main']==y and observed()['files']=='round Y\n' and observed()['clean']==''
    transcript.append(json.dumps(observed(),indent=2))
    (E/'local-merge-live.txt').write_text('\n'.join(transcript))
    return {'merge':'pass'}

def spawn_check(name,value='3',slow=None,noise=False):
    slow = int(slow) if slow is not None else None
    value = None if value == 'unset' else value
    case,home,project,env=init_case(name)
    (project/'treehouse.toml').write_text('max_trees = 1\nroot = "."\n')
    must(['git','-C',project,'add','treehouse.toml']); must(['git','-C',project,'commit','-qm','isolated pool configuration'])
    lease=''
    if slow is None:
        lease=must(['treehouse','get','--lease','--no-fetch'],env,project)
    else:
        hook=project/'.git/hooks/post-checkout'
        hook.write_text(f'#!/bin/sh\necho $$ > {case}/hook-started\nprintf "Treehouse slot setup is running for {slow} seconds\\n"\nsleep {slow}\ntouch {case}/hook-finished\n')
        hook.chmod(0o755)
    (home/'config/crew-harness').write_text('codex\n')
    task='live-'+name
    must(['bash','bin/fm-brief.sh',task,'project','--mode','local-only'],env)
    brief=home/'data'/task/'brief.md'
    brief.write_text(brief.read_text().replace('{TASK}','Exercise allocation of this disposable project.').replace('{FIRSTMATE_SPEC}','Do not edit files. This is a live allocation check.'))
    socketdir=must(['bash','bin/fm-lab-home.sh','tmux-dir',home])
    env.update(TMUX_TMPDIR=socketdir,SHELL='/bin/bash',BASH_ENV='/dev/null',ENV='/dev/null',PS1='prompt-before-command-'+('x'*31)+'% ',TERM='xterm-256color')
    if value is not None: env['FM_SPAWN_TREEHOUSE_TIMEOUT']=value
    rcfile=case/'bashrc'
    rcfile.write_text("PS1='prompt-before-command-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx% '\n")
    shell='/bin/bash --noprofile --rcfile '+str(rcfile)
    targs=['tmux','-L','fm-lab']
    captured=False; logs=[]; start=time.monotonic()
    try:
        # This is a shell substrate for exercising the public CLI, not a fake agent primary.
        must(targs+['-f','/dev/null','new-session','-d','-x','60','-y','24','-s','primary','-c',ROOT,shell],env)
        must(targs+['set-option','-g','default-shell','/bin/bash'],env)
        must(targs+['set-option','-g','default-command',shell],env)
        identity=must(targs+['display-message','-p','-t','primary','#{socket_path},#{pid},#{session_id}'],env)
        socket,pid,sid=identity.rsplit(',',2); env['TMUX']=socket+','+pid+','+sid.lstrip('$')
        cmd=['bash','bin/fm-spawn.sh',task,project,'codex --help','--mode','local-only','--yolo','off','--dispatch-override','Disposable live Treehouse validation']
        started=time.monotonic(); p=subprocess.Popen([str(a) for a in cmd],cwd=ROOT,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        last_noise=0
        while p.poll() is None:
            if time.monotonic()-started>135:
                p.terminate(); out,_=p.communicate(timeout=10); raise RuntimeError('public spawn exceeded 135s: '+out)
            rc,screen=run(targs+['capture-pane','-p','-t','primary:fm-'+task,'-S','-250'],env)
            if rc==0 and ('treehouse get' in screen or 'all ' in screen or 'slot setup' in screen):
                (E/(name+'-pane.txt')).write_text(screen); captured=True
            if noise and rc==0 and 'in use' in screen and time.monotonic()-last_noise>1:
                must(targs+['send-keys','-t','primary:fm-'+task,"printf 'directory-probe-noise\\n%.0s' {1..10}",'Enter'],env)
                last_noise=time.monotonic()
            time.sleep(0.25)
        out,_=p.communicate(timeout=5); elapsed=time.monotonic()-started
        logs.append('$ '+shlex.join([str(a) for a in cmd])); logs.append(f'FM_SPAWN_TREEHOUSE_TIMEOUT={value!r}\nelapsed={elapsed:.2f}s\nexit={p.returncode}\n'+out)
        meta=home/'state'/(task+'.meta')
        if slow is None:
            expect=value if value and value.strip('0') and value.isdigit() else '60'
            assert p.returncode!=0 and 'within '+expect+'s' in out, out
            assert 'in use' in out and 'pane output after' in out,out
            assert not meta.exists(),out
            assert elapsed>=int(expect) and elapsed<int(expect)+20,(elapsed,expect,out)
            assert 'prompt-before-command-' not in out.split('pane output after',1)[1].split('hint:',1)[0] or 'in use' in out
        elif slow>60:
            assert p.returncode==0,out
            assert meta.exists() and 'worktree=' in meta.read_text(),out
            assert elapsed>=slow,(elapsed,out)
            logs.append('Persisted public task metadata:\n'+meta.read_text())
        else:
            assert p.returncode!=0 and 'Setting up worktree' in out,out
            assert (case/'hook-started').exists() and not (case/'hook-finished').exists(),out
            hookpid=int((case/'hook-started').read_text()); os.kill(hookpid,0)
            logs.append(f'Real Treehouse post-checkout hook pid {hookpid} was still running at refusal; completion marker absent.')
            assert 'pane output after' in out,out
        logs.append('Treehouse status:\n'+must(['treehouse','status'],env,project))
        return {'name':name,'exit':p.returncode,'elapsed':elapsed,'result':'pass'}
    finally:
        (E/(name+'-live.txt')).write_text('\n'.join(logs))
        run(targs+['kill-server'],env)
        must(['bash','bin/fm-lab-home.sh','teardown',home])
        if (case/'hook-started').exists():
            hookpid=int((case/'hook-started').read_text())
            for _ in range(40):
                try: os.kill(hookpid,0)
                except ProcessLookupError: break
                time.sleep(0.25)
            else: raise RuntimeError(f'test hook process still alive: {hookpid}')

if __name__=='__main__':
    import sys
    mode=sys.argv[1]
    try:
        if mode=='merge': result=merge_checks()
        elif mode=='noise': result=spawn_check(mode,'20',noise=True)
        else: result=spawn_check(mode,*sys.argv[2:])
        print(json.dumps(result))
    except Exception:
        import traceback; traceback.print_exc(); sys.exit(1)

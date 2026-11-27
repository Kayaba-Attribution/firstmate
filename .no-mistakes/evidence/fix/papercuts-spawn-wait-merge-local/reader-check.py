import importlib.util,pathlib,json,time
p=pathlib.Path('~/.no-mistakes/evidence/01M8F3S89PY7DHF0BP2SKRTMWM')
spec=importlib.util.spec_from_file_location('driver',p/'live-checks.py'); d=importlib.util.module_from_spec(spec);spec.loader.exec_module(d)
case,home,proj,env=d.init_case('public-reader')
wt=case/'worker'; d.must(['git','-C',proj,'worktree','add','-qb','fm/reader',wt])
meta=home/'state/reader.meta'; status=home/'state/reader.status'; transcript=[]
socket=d.must(['bash','bin/fm-lab-home.sh','tmux-dir',home]);env['TMUX_TMPDIR']=socket
t=['tmux','-L','fm-lab']
def check(label,cmd):
    rc,out=d.run(cmd,env,timeout=25);transcript.append('$ '+label+'\n'+out+f'exit={rc}\n');return rc,out
try:
    d.must(t+['-f','/dev/null','new-session','-d','-s','primary','-x','80','-y','24','/bin/bash --noprofile --norc'],env)
    identity=d.must(t+['display-message','-p','-t','primary','#{socket_path},#{pid},#{session_id}'],env);a,b,c=identity.rsplit(',',2);env['TMUX']=a+','+b+','+c.lstrip('$')
    meta.write_text(f'kind=ship\nmode=local-only\nbranch=fm/reader\nproject={proj}\nworktree={wt}\nspawn_gen=reader-live\nwindow=primary:0\nharness=claude\n')
    # Synthetic idle recovery input, consumed by the real current-state CLI.
    d.must(['bash','bin/fm-busy-event.sh','arm',home/'state','reader','--state','idle','--source','fm-recovery','--event','synthetic-idle-recovery'],env)
    def commit(text):
        (wt/'result.txt').write_text(text+'\n');d.must(['git','-C',wt,'commit','-qam',text]);return d.must(['git','-C',wt,'rev-parse','HEAD'])
    x=commit('reader X'); status.write_text(f'done: ready in branch fm/reader at {x}\n')
    rc,out=check('bin/fm-crew-state.sh reader with named initial X',['bash','bin/fm-crew-state.sh','reader']);assert 'state: done' in out,out;assert f'local_done_head={x}' in meta.read_text()
    rc,out=check('bin/fm-merge-local.sh reader',['bash','bin/fm-merge-local.sh','reader']);assert rc==0,out
    mid=commit('unreported intermediate');status.write_text('done: ready in branch fm/reader\n')
    rc,out=check('bin/fm-crew-state.sh reader with stale unnamed report',['bash','bin/fm-crew-state.sh','reader']);assert 'state: blocked' in out and 'must name its head' in out,out;assert f'local_done_head={x}' in meta.read_text()
    z=commit('genuine reader Z');status.write_text(f'done: ready in branch fm/reader at {z}\n')
    rc,out=check('bin/fm-crew-state.sh reader with named next-round Z',['bash','bin/fm-crew-state.sh','reader']);assert 'state: done' in out,out;assert f'local_done_head={z}' in meta.read_text()
    unapproved=commit('unapproved reader head');status.write_text(f'done: ready in branch fm/reader at {unapproved}\n')
    rc,out=check('bin/fm-crew-state.sh reader with replacement for unlanded Z',['bash','bin/fm-crew-state.sh','reader']);assert 'state: blocked' in out and 'not yet landed' in out,out;assert f'local_done_head={z}' in meta.read_text()
    assert d.must(['git','-C',proj,'rev-parse','HEAD'])==x
    d.must(['git','-C',wt,'reset','--hard',z]);status.write_text(f'done: ready in branch fm/reader at {z}\n')
    rc,out=check('bin/fm-merge-local.sh reader lands reader-approved Z',['bash','bin/fm-merge-local.sh','reader']);assert rc==0,out
    assert d.must(['git','-C',proj,'rev-parse','HEAD'])==z and (proj/'result.txt').read_text()=='genuine reader Z\n'
    transcript.append(json.dumps({'main':z,'result.txt':(proj/'result.txt').read_text(),'clean':d.must(['git','-C',proj,'status','--porcelain'])}))
    print('Public done-reader and landing checks passed with synthetic readiness and idle-recovery inputs.')
finally:
    (p/'public-reader-live.txt').write_text('\n'.join(transcript))
    d.run(t+['kill-server'],env);d.must(['bash','bin/fm-lab-home.sh','teardown',home])

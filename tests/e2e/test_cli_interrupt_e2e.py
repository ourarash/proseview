"""Ctrl+C must release the CLI even while the browser has an SSE stream."""
import signal
import os
import subprocess
import sys
import time

import pytest

from .conftest import BOOT_TIMEOUT


def test_ctrl_c_stops_foreground_server_with_an_open_stream(server):
    with server.sse() as stream:
        interrupt = getattr(signal,'CTRL_BREAK_EVENT',signal.SIGINT)
        server.proc.send_signal(interrupt)
        assert server.proc.wait(timeout=5) == 0
    assert not (server.root/'.proseview/server.json').exists()


@pytest.mark.skipif(os.name == 'nt',reason='POSIX inherited SIGINT disposition')
def test_cli_restores_ctrl_c_when_the_launcher_ignored_sigint(repo,agent_bin,fake_home):
    from .conftest import _server_env
    script = ('import signal; signal.signal(signal.SIGINT,signal.SIG_IGN); '
              'from proseview.cli import main; raise SystemExit(main(' + repr(['--root',str(repo),'--port','0','--no-open']) + '))')
    proc = subprocess.Popen([sys.executable,'-c',script],env=_server_env(agent_bin,fake_home),stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    try:
        runtime = repo/'.proseview/server.json'
        deadline = time.monotonic()+BOOT_TIMEOUT
        while not runtime.exists() and time.monotonic()<deadline:
            if proc.poll() is not None:
                pytest.fail(proc.stderr.read().decode())
            time.sleep(.03)
        assert runtime.exists()
        proc.send_signal(signal.SIGINT)
        assert proc.wait(timeout=5) == 0
        assert not runtime.exists()
    finally:
        if proc.poll() is None:
            proc.kill(); proc.wait(timeout=5)


@pytest.mark.skipif(os.name == 'nt',reason='POSIX terminal-generated Ctrl+C')
def test_terminal_ctrl_c_still_works_on_a_second_launch(repo,agent_bin,fake_home,tmp_path):
    import json
    import pty
    import select
    import shutil
    import termios
    import urllib.request
    from .conftest import _server_env

    # Model a background CLI that tries to initialize a terminal UI despite
    # receiving its JSON-RPC over pipes. It must have no controlling terminal.
    isolated_bin = tmp_path/'terminal-agent-bin'
    shutil.copytree(agent_bin,isolated_bin)
    codex = isolated_bin/'codex'
    script = codex.read_text()
    first,rest = script.split('\n',1)
    codex.write_text(first + '\nimport os, tty\ntry:\n    fd = os.open("/dev/tty", os.O_RDWR)\n    tty.setraw(fd)\n    os.close(fd)\n    tty_state = "attached"\nexcept OSError:\n    tty_state = "detached"\nwith open(os.environ["PROSEVIEW_TTY_PROBE"],"w") as probe:\n    probe.write(tty_state)\n' + rest)
    env = _server_env(isolated_bin,fake_home)
    probe = tmp_path/'agent-terminal-state'
    env['PROSEVIEW_TTY_PROBE'] = str(probe)
    command = [sys.executable,'-m','proseview','--root',str(repo),'--port','0','--interval','0.1','--no-open']
    for attempt in range(2):
        probe.unlink(missing_ok=True)
        pid,master = pty.fork()
        if pid == 0:
            os.execvpe(command[0],command,env)
        ended = False
        output = bytearray()
        try:
            runtime = repo/'.proseview/server.json'
            deadline = time.monotonic()+BOOT_TIMEOUT
            while not runtime.exists() and time.monotonic()<deadline:
                if select.select([master],[],[],.03)[0]:
                    output.extend(os.read(master,65536))
            assert runtime.exists(),output.decode(errors='replace')
            port = json.loads(runtime.read_text())['port']
            with urllib.request.urlopen(f'http://localhost:{port}/',timeout=10) as response:
                response.read()
            runtime_data = json.loads(runtime.read_text())
            request = urllib.request.Request(f'http://localhost:{port}/api/discuss/conversations/open',
                data=json.dumps({'kind':'scene','path':'ch01/01-opening.md'}).encode(),
                headers={'Content-Type':'application/json','X-Proseview-Session':runtime_data['session_token']})
            with urllib.request.urlopen(request,timeout=10) as response:
                assert json.load(response)['ok']
            scene = repo/'manuscript/ch01/01-opening.md'
            scene.write_text(scene.read_text()+f'\nTerminal interrupt test {attempt}.\n')
            with urllib.request.urlopen(f'http://localhost:{port}/',timeout=10) as response:
                response.read()
            deadline = time.monotonic()+5
            while not probe.exists() and time.monotonic()<deadline:
                time.sleep(.03)
            assert probe.read_text() == 'detached'
            flags = termios.tcgetattr(master)[3]
            assert flags & termios.ISIG, 'background agent disabled terminal signals'
            assert flags & termios.ECHO, 'background agent disabled terminal echo'
            os.write(master,b'\x03')
            deadline = time.monotonic()+5
            while time.monotonic()<deadline:
                who,status = os.waitpid(pid,os.WNOHANG)
                if who:
                    ended = True
                    assert os.waitstatus_to_exitcode(status) == 0
                    break
                time.sleep(.03)
            assert ended,'terminal Ctrl+C did not stop the CLI'
            assert not runtime.exists()
        finally:
            os.close(master)
            if not ended:
                try:
                    os.kill(pid,signal.SIGKILL)
                except ProcessLookupError:
                    pass
                os.waitpid(pid,0)

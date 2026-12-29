"""PlayCover 网易大神。坐标使用窗口截图的原始像素，含标题栏。"""
import argparse
import os
import signal
import json
from pathlib import Path
import subprocess
import tempfile
import time
from coach_tools import session
from game_power import OCR
from runtime_paths import ROOT, SCRIPTS, exclusive, run_path

BUNDLE = 'com.netease.godlike'
APP = Path.home()/'Library/Containers/io.playcover.PlayCover/Applications'/(BUNDLE+'.app')
QUERY = """
import AppKit
let id = "com.netease.godlike"
let apps = NSRunningApplication.runningApplications(withBundleIdentifier:id)
guard apps.count == 1, let app = apps.first, app.isActive else {exit(3)}
let ws = CGWindowListCopyWindowInfo([.optionOnScreenOnly,.excludeDesktopElements], kCGNullWindowID) as! [[String:Any]]
let targets = ws.filter { ($0["kCGWindowOwnerPID"] as? Int32) == app.processIdentifier && ($0["kCGWindowLayer"] as? Int) == 0 }
guard let w = targets.first, let box = w["kCGWindowBounds"] as? [String:Any], (box["Width"] as? Int ?? 0)>300 else {exit(4)}
let info:[String:Any] = ["id":w["kCGWindowNumber"]!,"pid":app.processIdentifier,"bounds":box]
print(String(data:try JSONSerialization.data(withJSONObject:info),encoding:.utf8)!)
"""

def window():
    proc = subprocess.run(['swift','-e',QUERY],capture_output=True,text=True,timeout=15)
    if proc.returncode:
        raise RuntimeError('请确认只有一个网易大神 iOS 窗口且在前台。'+proc.stderr[:180])
    return json.loads(proc.stdout)

def capture(f):
    w=window()
    subprocess.run(['screencapture','-x','-o','-l'+str(w['id']),'-t','png',str(f)],check=True)
    with f.open('rb') as stream:
        header=stream.read(24)
    size=tuple(int.from_bytes(header[n:n+4],'big') for n in (16,20))
    return w,size

def hub(w,size,labels,cmd):
    if size!=(1478,860) or (w['bounds']['Width'],w['bounds']['Height'])!=size:
        raise RuntimeError("请先核对窗口大小和入口位置，不复用其他尺寸坐标")
    texts=[i['text'] for i in labels]
    if not all(t in texts for t in ('人品值','视频福利')):
        raise RuntimeError("请先进入实况足球圈的玩必备")
    x,y=session.target_point(w,(380,407),size)
    script="""
import ApplicationServices
var el:AXUIElement?
AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(),Float(XPOS),Float(YPOS),&el)
guard let element=el else{exit(1)}
var val:CFTypeRef?
AXUIElementCopyAttributeValue(element,"AXDescription" as CFString,&val)
print(val as? String ?? "")
""".replace('XPOS',str(x)).replace('YPOS',str(y))
    desc=subprocess.check_output(['swift','-e',script],text=True,timeout=8)
    if not all(t in desc for t in ('实况足球','人品值','视频福利')) or 'Online' in desc:
        raise RuntimeError('无法核对实况足球圈')
    done='已签' in desc
    print('实况足球圈', '已签' if done else '待核对签到')
    if cmd=='hub' or (cmd=='sign' and done):
        return
    if cmd=='sign' and '签到' not in desc:
        raise RuntimeError('未见签到按钮')
    if window()!=w:
        raise RuntimeError('窗口变化')
    session.click_at(w,{'wallet':(118,316),'video':(468,316),'sign':(380,407)}[cmd],size)


def quit_app(pid, recover=False):
    def identity(*, quitting=False):
        r = subprocess.run(['ps','-ww','-p',str(pid),'-o','lstart=,comm='],
                           capture_output=True, text=True, timeout=4)
        if r.returncode == 1 and not r.stdout.strip() and not r.stderr:
            return None
        r.check_returncode()
        value = r.stdout.strip()
        if value.split(None, 5)[-1:] != [str(APP/'godlike_iOS')]:
            # During exit ps can lose the executable path before the PID disappears.
            if quitting:
                time.sleep(.2)
                if identity() is None:
                    return None
            raise RuntimeError('大神进程路径不符')
        return value

    original = identity()
    if not original:
        raise RuntimeError('原进程不存在，请重新核对')

    def still_stuck():
        if identity() != original:
            raise RuntimeError('大神进程已变化')
        if recover:
            ids = subprocess.check_output(['pgrep','-x','godlike_iOS'], text=True, timeout=4)
            if ids.split() != [str(pid)] or any(w['pid']==pid for w in session.read_info()['windows']):
                raise RuntimeError('大神已有窗口或进程不唯一，请重新核对')

    still_stuck()
    try:
        subprocess.run(['osascript','-e',f'tell application id "{BUNDLE}" to quit'],timeout=4)
    except subprocess.TimeoutExpired:
        pass
    for sig, polls in [(signal.SIGTERM, 10), (signal.SIGKILL, 25), (None, 10)]:
        for _ in range(polls):
            if identity(quitting=True) is None:
                return
            time.sleep(.2)
        if sig is None or (sig == signal.SIGKILL and not recover):
            raise RuntimeError('大神进程未退出，请检查窗口')
        still_stuck()
        os.kill(pid, sig)

def action(cmd,args):
    if cmd=='open':
        subprocess.run(['open',APP],check=True,timeout=15)
        time.sleep(3)
        if getattr(args,'fit',False):
            w=window()
            if (w['bounds']['Width'],w['bounds']['Height']) != (1478,860):
                script=f'tell application "System Events" to tell (first process whose unix id is {w["pid"]}) to set size of window 1 to {{1478,860}}'
                subprocess.run(['osascript','-e',script],check=True,timeout=8)
                time.sleep(1)
                b=window()['bounds']
                if (b['Width'],b['Height'])!=(1478,860):
                    raise RuntimeError('无法恢复实测尺寸，请重新核对页面')
    if cmd=='close':
        with exclusive(ROOT / 'GAME_CONTROL.lock'):
            action('close-app', args)
            subprocess.run([SCRIPTS/'mobile/game', 'close-host'], check=True)
        return
    if cmd=='close-app':
        return quit_app(window()['pid'])
    if cmd=='recover':
        with exclusive(ROOT / 'GAME_CONTROL.lock'):
            quit_app(args.pid, recover=True)
            return action('open', args)
    with tempfile.TemporaryDirectory() as tmp:
        f=Path(tmp)/'screen.png'
        try:
            w,size=capture(f)
        except RuntimeError:
            if cmd!='open':
                raise
            subprocess.run(['open','-b',BUNDLE],check=True,timeout=15)
            time.sleep(2)
            w,size=capture(f)
        if cmd=='shot':
            out=Path(args.file)
            if out.suffix!='.png' or out.exists():
                raise ValueError('用尚不存在的 .png 文件名')
            with out.open('xb') as dest:
                dest.write(f.read_bytes())
            print(size)
            return
        labels=json.loads(subprocess.check_output([OCR,f,'--json'],timeout=15))
        if cmd in ('read','open'):
            print(*size)
            for a in labels:
                print(round(a['x']+a['w']/2), round(a['y']+a['h']/2), a['text'])
            return
        if any(k in a['text'] for a in labels for k in ('输入验证码','用户协议与隐私','手机号登录','一键登录')):
            raise RuntimeError('需要本人登录或确认协议')
        if cmd in ('hub','wallet','video','sign'):
            return hub(w,size,labels,cmd)
        if cmd=='scroll':
            x,y=session.target_point(w,args.xy,size)
            if abs(args.delta)>2000 or window()!=w:
                raise RuntimeError('滚动距离过大或前台变化')
            subprocess.run([session.MACTL,'move',str(x),str(y)],check=True)
            if session.screen_point_owner(x,y)!=w['pid']:
                raise RuntimeError('滚动位置被遮挡')
            subprocess.run(['swift','-e',f'import CoreGraphics;let e=CGEvent(scrollWheelEvent2Source:nil,units:.pixel,wheelCount:1,wheel1:{args.delta},wheel2:0,wheel3:0)!;e.location=CGPoint(x:{x},y:{y});e.post(tap:.cghidEventTap)'],check=True,timeout=8)
            return
        if cmd=='tap':
            matches=[a for a in labels if a['text'].strip()==args.label]
            if len(matches)!=1:
                raise RuntimeError('找不到唯一目标，请读屏确认')
            a=matches[0]
            coords=[round(a['x']+a['w']/2),round(a['y']+a['h']/2)]
        else:
            coords=args.xy
        if window()!=w:
            raise RuntimeError('窗口已变化')
        points=[]
        for x,y in zip(coords[::2],coords[1::2]):
            if y*w['bounds']['Height']/size[1] < 29:
                raise ValueError('拒绝点击标题栏')
            points.extend(session.target_point(w,(x,y),size))
        subprocess.run([session.MACTL,'drag' if cmd=='drag' else 'click',*map(str,points)],check=True,timeout=6)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('recover', help='仅恢复已确认卡死、无窗口的独占进程').add_argument('pid',type=int)
    sub.add_parser('open').add_argument('--fit',action='store_true')
    for name in ('read','close','close-app','hub','wallet','video','sign'):
        sub.add_parser(name)
    sub.add_parser('shot').add_argument('file',type=run_path)
    sub.add_parser('tap').add_argument('label')
    for name,n in [('click',2),('drag',4)]:
        sub.add_parser(name).add_argument('xy',type=int,nargs=n)
    wheel=sub.add_parser('scroll')
    wheel.add_argument('xy',type=int,nargs=2)
    wheel.add_argument('delta',type=int)
    a=p.parse_args()
    action(a.command,a)

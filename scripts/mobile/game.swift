import AppKit
import CoreGraphics
var args = CommandLine.arguments
let full = args.dropFirst().first == "--full"
if full { args.remove(at: 1) }
let containers = NSHomeDirectory() + "/Library/Containers/io.playcover.PlayCover/Applications/"

func quitAndWait(_ app: NSRunningApplication) {
    guard app.terminate() else { print("退出请求失败"); exit(5) }
    for _ in 0..<60 {
        RunLoop.current.run(until: Date().addingTimeInterval(0.1))
        if app.isTerminated { return }
    }
    print("应用尚未退出，请检查窗口")
    exit(5)
}

if args.count == 2 && ["close", "close-host"].contains(args[1]) {
    let workspace = NSWorkspace.shared
    if args[1] == "close" {
        let games = workspace.runningApplications.filter {
            $0.executableURL?.path.hasPrefix(containers + "com.netease.pes.app/PesMobile") == true
        }
        if !games.isEmpty {
            guard games.count == 1, games[0].isActive else { print("请核对手游前台"); exit(3) }
            quitAndWait(games[0])
            print("手游已退出")
        }
    }
    let hosts = NSRunningApplication.runningApplications(withBundleIdentifier: "io.playcover.PlayCover")
    if hosts.isEmpty { print("PlayCover 未运行"); exit(0) }
    guard hosts.count == 1, hosts[0].executableURL?.lastPathComponent == "PlayCover",
          !workspace.runningApplications.contains(where: {
              $0.executableURL?.path.hasPrefix(containers) == true ||
              $0.bundleURL?.path.hasPrefix(containers) == true
          }) else { print("PlayCover 仍有应用或实例待核对，已保留"); exit(4) }
    quitAndWait(hosts[0])
    print("PlayCover 已退出")
    exit(0)
}

let matches = NSWorkspace.shared.runningApplications.filter { $0.executableURL?.path.contains("com.netease.pes.app/PesMobile") == true }
 guard matches.count == 1 else {exit(2)}
let pid = matches[0].processIdentifier
guard let app=NSRunningApplication(processIdentifier:pid),app.executableURL?.path.contains("com.netease.pes.app/PesMobile") == true else {exit(2)}
let raw = CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as? [[String:Any]] ?? []
if args.count==1 {print("screen",CGPreflightScreenCaptureAccess(),"ax",AXIsProcessTrusted(),raw.count,app.isActive)}

for win in raw {
 guard win["kCGWindowOwnerPID"] as? Int==Int(pid),let id=win["kCGWindowNumber"] as? Int,let b=win["kCGWindowBounds"] as? [String:Double],let w=b["Width"],let h=b["Height"],w>600,h>400 else {continue}
 if args.count==1 {print(id,b);continue}
 let valid = full ? (w == 1280 && h == 800 && b["X"] == 0 && b["Y"] == 0) : abs(w/h-1.72)<0.04
 guard app.isActive, valid else {exit(3)}
 let width = full ? 1280.0 : 739.0
 let height = full ? 800.0 : 429.5
 if args[1]=="get" { print(id);exit(0) }
 guard (args.count==3 || args.count==5), AXIsProcessTrusted() else {exit(3)}
 for i in 1..<args.count {
   guard let value = Double(args[i]), value >= 0, value < (i % 2 == 1 ? width : height) else { exit(3) }
 }
 let p=CGPoint(x:b["X"]!+Double(args[1])!*w/width,y:b["Y"]!+Double(args[2])!*h/height)
 let el=AXUIElementCreateSystemWide()
 var target:AXUIElement?
 guard AXUIElementCopyElementAtPosition(el,Float(p.x),Float(p.y),&target) == .success,let elem=target else {exit(4)}
 var pp:pid_t=0
 AXUIElementGetPid(elem,&pp)
 guard pp==pid else {print("other", NSRunningApplication(processIdentifier:pp)?.localizedName ?? "unknown");exit(5)}
 if args.count==5 {
   let q=CGPoint(x:b["X"]!+Double(args[3])!*w/width,y:b["Y"]!+Double(args[4])!*h/height)
   var end: AXUIElement?
   guard AXUIElementCopyElementAtPosition(el,Float(q.x),Float(q.y),&end) == .success,
         let last=end, AXUIElementGetPid(last,&pp) == .success, pp==pid else {exit(5)}
   func emit(_ type:CGEventType,_ point:CGPoint,_ us:useconds_t){
    CGEvent(mouseEventSource:nil,mouseType:type,mouseCursorPosition:point,mouseButton:.left)?.post(tap:.cghidEventTap)
    usleep(us)
   }
   emit(.mouseMoved,p,55000); emit(.leftMouseDown,p,140000)
   for step in 1...36 {
    let f = CGFloat(step)/36.0
    emit(.leftMouseDragged,CGPoint(x:p.x+f*(q.x-p.x),y:p.y+f*(q.y-p.y)),14000)
   }
   usleep(220000); emit(.leftMouseUp,q,70000); exit(0)
 }
 for (event,delay) in [(CGEventType.mouseMoved,30000),(.leftMouseDown,110000),(.leftMouseUp,30000)] {
   CGEvent(mouseEventSource:nil,mouseType:event,mouseCursorPosition:p,mouseButton:.left)?.post(tap:.cghidEventTap)
   usleep(useconds_t(delay))
 }
 exit(0)
}
if args.count>1 {exit(6)}

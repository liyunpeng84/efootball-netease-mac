import AppKit
import CoreGraphics
let matches = NSWorkspace.shared.runningApplications.filter { $0.executableURL?.path.contains("com.netease.pes.app/PesMobile") == true }
 guard matches.count == 1 else {exit(2)}
let pid = matches[0].processIdentifier
guard let app=NSRunningApplication(processIdentifier:pid),app.executableURL?.path.contains("com.netease.pes.app/PesMobile") == true else {exit(2)}
let raw = CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as? [[String:Any]] ?? []
let args=CommandLine.arguments
if args.count==1 {print("screen",CGPreflightScreenCaptureAccess(),"ax",AXIsProcessTrusted(),raw.count,app.isActive)}

for win in raw {
 guard win["kCGWindowOwnerPID"] as? Int==Int(pid),let id=win["kCGWindowNumber"] as? Int,let b=win["kCGWindowBounds"] as? [String:Double],let w=b["Width"],let h=b["Height"],w>600 else {continue}
 if args.count==1 {print(id,b);continue}
 guard app.isActive, abs(w/h-1.72)<0.04 else {exit(3)}
 if args[1]=="get" { print(id);exit(0) }
 guard (args.count==3 || args.count==5), AXIsProcessTrusted() else {exit(3)}
 for i in 1..<args.count {
   guard let value = Double(args[i]), value >= 0, value < (i % 2 == 1 ? 739 : 429.5) else { exit(3) }
 }
 let p=CGPoint(x:b["X"]!+Double(args[1])!*w/739,y:b["Y"]!+Double(args[2])!*h/429.5)
 let el=AXUIElementCreateSystemWide()
 var target:AXUIElement?
 guard AXUIElementCopyElementAtPosition(el,Float(p.x),Float(p.y),&target) == .success,let elem=target else {exit(4)}
 var pp:pid_t=0
 AXUIElementGetPid(elem,&pp)
 guard pp==pid else {print("other", NSRunningApplication(processIdentifier:pp)?.localizedName ?? "unknown");exit(5)}
 if args.count==5 {
   let q=CGPoint(x:b["X"]!+Double(args[3])!*w/739,y:b["Y"]!+Double(args[4])!*h/429.5)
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

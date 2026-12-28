// Experimental, macOS only. Never post to a system event tap.
import AppKit

func require(_ condition: Bool) {
    if !condition { fputs("后台窗口或输入条件不符\n", stderr); exit(2) }
}

let args = CommandLine.arguments
let names = ["eFootballOnline.exe", "FeverGamesInstaller.exe"]
if args.count == 2 && args[1] == "watch" {
    _ = NSWorkspace.shared.notificationCenter.addObserver(
        forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main
    ) { note in
        if let app = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication,
           names.contains(app.localizedName ?? "") || app.localizedName == "CrossOver" {
            print("activated", app.processIdentifier)
            fflush(stdout)
        }
    }
    print("ready")
    fflush(stdout)
    RunLoop.main.run()
}

require(args.count >= 4)
let command = args[1]
guard let pid = Int32(args[2]), pid > 0, let app = NSRunningApplication(processIdentifier: pid),
      app.localizedName == args[3], names.contains(args[3]), !app.isActive else { exit(2) }
if command == "quit" {
    require(app.terminate())
    exit(0)
}

require(args.count == 11 && CGPreflightPostEventAccess())
let id = UInt32(args[4])!
let rect = CGRect(x: Double(args[5])!, y: Double(args[6])!, width: Double(args[7])!, height: Double(args[8])!)
let local = CGPoint(x: Double(args[9])!, y: Double(args[10])!)
let windows = CGWindowListCopyWindowInfo(.optionIncludingWindow, id) as? [[String:Any]]
guard let w = windows?.first, w["kCGWindowOwnerPID"] as? Int32 == pid,
      w["kCGWindowOwnerName"] as? String == args[3], w["kCGWindowIsOnscreen"] as? Bool == true,
      CGRect(dictionaryRepresentation: w["kCGWindowBounds"] as! CFDictionary) == rect,
      !app.isTerminated, !app.isActive else { exit(3) }

if command == "pause" {
    require(args[3] == names[0])
    let down = CGEvent(keyboardEventSource: nil, virtualKey: 11, keyDown: true)!
    let up = CGEvent(keyboardEventSource: nil, virtualKey: 11, keyDown: false)!
    down.flags = []
    up.flags = []
    down.postToPid(pid)
    usleep(140000)
    up.postToPid(pid)
} else {
    // The public location alone reaches Wine at the window corner on some macOS versions.
    guard let symbol = dlsym(dlopen(nil, RTLD_LAZY), "CGEventSetWindowLocation") else { exit(4) }
    let setLocal = unsafeBitCast(symbol, to: (@convention(c) (CGEvent, CGPoint) -> Void).self)
    let point = CGPoint(x: rect.minX + local.x, y: rect.minY + local.y)
    require(rect.contains(point) && local.y > 30)
    func send(_ e: CGEvent, offset: CGFloat = 0) {
        e.flags = []
        e.location = CGPoint(x: point.x - offset, y: point.y)
        for field in [CGEventField.mouseEventWindowUnderMousePointer,
                      .mouseEventWindowUnderMousePointerThatCanHandleThisEvent, CGEventField(rawValue: 51)!] {
            e.setIntegerValueField(field, value: Int64(id))
        }
        setLocal(e, CGPoint(x: local.x - offset, y: local.y))
        e.postToPid(pid)
    }
    if command == "scroll" {
        send(CGEvent(scrollWheelEvent2Source: nil, units: .line, wheelCount: 1,
                     wheel1: -5, wheel2: 0, wheel3: 0)!)
    } else {
        require(command == "click" || (command == "slider" && args[3] == names[0]))
        var offset: CGFloat = 0
        for type in [CGEventType.leftMouseDown, .leftMouseUp] {
            let e = CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: point, mouseButton: .left)!
            e.setIntegerValueField(.mouseEventClickState, value: 1)
            send(e, offset: offset)
            if command == "slider" && type == .leftMouseDown {
                usleep(90000)
                for step in 1...16 {
                    offset = (local.x - rect.width * 0.48) * CGFloat(step) / 16
                    let drag = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDragged,
                                       mouseCursorPosition: point, mouseButton: .left)!
                    send(drag, offset: offset)
                    usleep(35000)
                }
            }
            if type == .leftMouseDown { usleep(90000) }
        }
    }
}
require(!app.isActive)

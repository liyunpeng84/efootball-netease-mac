// mactl - macOS 鼠标/键盘/窗口控制小工具（eFootball 挑战赛自动化用）
// 编译: swiftc -O mactl.swift -o mactl
// 依赖权限: 辅助功能(点击/按键/窗口管理) + 屏幕录制(capture)

import Foundation
import CoreGraphics
import AppKit
import ApplicationServices

// ---------- 鼠标 / 键盘 ----------
func move(_ p: CGPoint) {
    CGEvent(mouseEventSource: nil, mouseType: .mouseMoved,
            mouseCursorPosition: p, mouseButton: .left)?.post(tap: .cghidEventTap)
}

func clickOnce(_ p: CGPoint, button: CGMouseButton = .left) {
    move(p); usleep(70_000)
    let downType: CGEventType = (button == .left) ? .leftMouseDown : .rightMouseDown
    let upType: CGEventType   = (button == .left) ? .leftMouseUp   : .rightMouseUp
    CGEvent(mouseEventSource: nil, mouseType: downType, mouseCursorPosition: p, mouseButton: button)?
        .post(tap: .cghidEventTap)
    usleep(60_000)
    CGEvent(mouseEventSource: nil, mouseType: upType, mouseCursorPosition: p, mouseButton: button)?
        .post(tap: .cghidEventTap)
}

func drag(_ from: CGPoint, _ to: CGPoint) {
    move(from); usleep(120_000)
    CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: from, mouseButton: .left)?
        .post(tap: .cghidEventTap)
    let steps = 20
    for i in 1...steps {
        let t = Double(i) / Double(steps)
        let p = CGPoint(x: from.x + (to.x - from.x) * t, y: from.y + (to.y - from.y) * t)
        CGEvent(mouseEventSource: nil, mouseType: .leftMouseDragged, mouseCursorPosition: p, mouseButton: .left)?
            .post(tap: .cghidEventTap)
        usleep(12_000)
    }
    CGEvent(mouseEventSource: nil, mouseType: .leftMouseUp, mouseCursorPosition: to, mouseButton: .left)?
        .post(tap: .cghidEventTap)
}

func keyStroke(_ vk: CGKeyCode, flags: CGEventFlags = []) {
    let src = CGEventSource(stateID: .hidSystemState)
    let d = CGEvent(keyboardEventSource: src, virtualKey: vk, keyDown: true);  d?.flags = flags
    let u = CGEvent(keyboardEventSource: src, virtualKey: vk, keyDown: false); u?.flags = flags
    d?.post(tap: .cghidEventTap); usleep(40_000); u?.post(tap: .cghidEventTap)
}

// ---------- CoreGraphics 窗口列表 ----------
func printWindowsCG() {
    let opts = CGWindowListOption(arrayLiteral: .optionOnScreenOnly, .excludeDesktopElements)
    guard let list = CGWindowListCopyWindowInfo(opts, kCGNullWindowID) as? [[String: Any]] else { return }
    for w in list {
        let owner = w[kCGWindowOwnerName as String] as? String ?? "?"
        let name  = w[kCGWindowName as String] as? String ?? ""
        var x = 0.0, y = 0.0, ww = 0.0, hh = 0.0
        if let b = w[kCGWindowBounds as String] as? [String: Any] {
            x = b["X"] as? Double ?? 0; y = b["Y"] as? Double ?? 0
            ww = b["Width"] as? Double ?? 0; hh = b["Height"] as? Double ?? 0
        }
        if ww < 40 || hh < 40 { continue }
        print(String(format: "owner=%@ | title=%@ | x=%.0f y=%.0f w=%.0f h=%.0f | center=(%.0f,%.0f)",
                     owner, name, x, y, ww, hh, x + ww/2, y + hh/2))
    }
}

// ---------- Accessibility 窗口管理 ----------
func axVal(_ el: AXUIElement, _ attr: String) -> CFTypeRef? {
    var v: CFTypeRef?
    return AXUIElementCopyAttributeValue(el, attr as CFString, &v) == .success ? v : nil
}
func axPos(_ w: AXUIElement) -> CGPoint? {
    guard let v = axVal(w, kAXPositionAttribute as String) else { return nil }
    var p = CGPoint.zero
    AXValueGetValue(v as! AXValue, .cgPoint, &p)
    return p
}
func axSize(_ w: AXUIElement) -> CGSize? {
    guard let v = axVal(w, kAXSizeAttribute as String) else { return nil }
    var s = CGSize.zero
    AXValueGetValue(v as! AXValue, .cgSize, &s)
    return s
}
func axTitle(_ w: AXUIElement) -> String { (axVal(w, kAXTitleAttribute as String) as? String) ?? "" }

func findApp(_ key: String) -> (pid_t, String, NSRunningApplication?)? {
    for a in NSWorkspace.shared.runningApplications {
        if String(a.processIdentifier) == key { return (a.processIdentifier, a.localizedName ?? key, a) }
    }
    for a in NSWorkspace.shared.runningApplications {
        let n = a.localizedName ?? ""
        let b = a.bundleURL?.lastPathComponent ?? ""
        let e = a.executableURL?.lastPathComponent ?? ""
        if n.localizedCaseInsensitiveContains(key) || b.localizedCaseInsensitiveContains(key)
            || e.localizedCaseInsensitiveContains(key) {
            return (a.processIdentifier, n.isEmpty ? key : n, a)
        }
    }
    if let pid = pid_t(key) { return (pid, key, nil) }
    return nil
}
func winList(_ pid: pid_t) -> [AXUIElement] {
    let app = AXUIElementCreateApplication(pid)
    return (axVal(app, kAXWindowsAttribute as String) as? [AXUIElement]) ?? []
}

// ---------- 权限自检 ----------
func permissionCheck() {
    print("辅助功能(Accessibility): \(AXIsProcessTrusted() ? "✅ 已授权" : "❌ 未授权")")
    let ok = CGPreflightScreenCaptureAccess()
    print("屏幕录制(Screen Recording): \(ok ? "✅ 已授权" : "❌ 未授权")")
}

// ---------- 主入口 ----------
let args = CommandLine.arguments
guard args.count >= 2 else {
    print("""
    usage:
      mactl check                          权限自检
      mactl windows                        列出窗口(CG坐标)
      mactl pos                            当前鼠标坐标
      mactl move  <x> <y>                  移动鼠标
      mactl click <x> <y>                  左键单击
      mactl dclick <x> <y>                 左键双击
      mactl rclick <x> <y>                 右键单击
      mactl drag  <x1> <y1> <x2> <y2>      拖拽
      mactl key   <vk>                     按键(虚拟键码)
      mactl sleep <ms>                     等待
      --- 窗口管理(AX) ---
      mactl apps                           列出运行中的 App
      mactl axwin  <pid|name>              列出某 App 的 AX 窗口
      mactl axmin  <pid|name> [idx]        最小化窗口
      mactl axraise <pid|name> [idx]       置顶窗口
      mactl axmove <pid|name> <x> <y> [idx]  移动窗口
      mactl axsize <pid|name> <w> <h> [idx]  调整窗口大小
      mactl axzoom <pid|name> [idx]        最大化(适配屏幕可视区)
    """)
    exit(2)
}
func num(_ i: Int) -> Double { Double(args[i]) ?? 0 }
func idxOrZero(_ i: Int) -> Int { args.count > i ? (Int(args[i]) ?? 0) : 0 }

switch args[1] {
case "check":   permissionCheck()
case "windows": printWindowsCG()
case "pos":     let p = CGEvent(source: nil)?.location ?? .zero; print("\(Int(p.x)),\(Int(p.y))")
case "move":    move(CGPoint(x: num(2), y: num(3)))
case "click":   clickOnce(CGPoint(x: num(2), y: num(3)))
case "dclick":  let p = CGPoint(x: num(2), y: num(3)); clickOnce(p); usleep(90_000); clickOnce(p)
case "rclick":  clickOnce(CGPoint(x: num(2), y: num(3)), button: .right)
case "drag":    drag(CGPoint(x: num(2), y: num(3)), CGPoint(x: num(4), y: num(5)))
case "key":     keyStroke(CGKeyCode(args[2]) ?? 36)
case "sleep":   usleep(UInt32(num(2) * 1000))

case "apps":
    for a in NSWorkspace.shared.runningApplications where a.activationPolicy != .prohibited {
        print("pid=\(a.processIdentifier) name=\(a.localizedName ?? "") exec=\(a.executableURL?.lastPathComponent ?? "") active=\(a.isActive)")
    }

case "axwin":
    guard let (pid, name, _) = findApp(args[2]) else { print("未找到 App: \(args[2])"); exit(1) }
    print("App: \(name) pid=\(pid)")
    for (i, w) in winList(pid).enumerated() {
        let p = axPos(w) ?? .zero, s = axSize(w) ?? .zero
        print(String(format: "  [%d] title=%@ pos=(%.0f,%.0f) size=(%.0f,%.0f)", i, axTitle(w), p.x, p.y, s.width, s.height))
    }

case "axmin", "axraise", "axzoom":
    guard let (pid, name, app) = findApp(args[2]) else { print("未找到 App: \(args[2])"); exit(1) }
    let ws = winList(pid); let i = idxOrZero(3)
    guard i < ws.count else { print("窗口索引越界 (\(i) / \(ws.count))"); exit(1) }
    if args[1] == "axmin" {
        app?.activate()
        AXUIElementSetAttributeValue(ws[i], kAXMinimizedAttribute as CFString, kCFBooleanTrue)
        print("已最小化 \(name) 窗口[\(i)]")
    } else if args[1] == "axraise" {
        app?.activate()
        AXUIElementPerformAction(ws[i], kAXRaiseAction as CFString)
        print("已置顶 \(name) 窗口[\(i)]")
    } else {
        var p = CGPoint(x: 0, y: 25); var s = CGSize(width: 1920, height: 1055)
        if let v = AXValueCreate(.cgPoint, &p) { AXUIElementSetAttributeValue(ws[i], kAXPositionAttribute as CFString, v) }
        if let v = AXValueCreate(.cgSize, &s)  { AXUIElementSetAttributeValue(ws[i], kAXSizeAttribute as CFString, v) }
        print("已最大化 \(name) 窗口[\(i)]")
    }

case "axmove":
    guard let (pid, name, _) = findApp(args[2]) else { print("未找到 App: \(args[2])"); exit(1) }
    let ws = winList(pid); let i = idxOrZero(5)
    guard i < ws.count else { print("窗口索引越界"); exit(1) }
    var p = CGPoint(x: num(3), y: num(4))
    if let v = AXValueCreate(.cgPoint, &p) { AXUIElementSetAttributeValue(ws[i], kAXPositionAttribute as CFString, v) }
    print("已移动 \(name) 窗口[\(i)] -> (\(Int(num(3))),\(Int(num(4))))")

case "axsize":
    guard let (pid, name, _) = findApp(args[2]) else { print("未找到 App: \(args[2])"); exit(1) }
    let ws = winList(pid); let i = idxOrZero(5)
    guard i < ws.count else { print("窗口索引越界"); exit(1) }
    var s = CGSize(width: num(3), height: num(4))
    if let v = AXValueCreate(.cgSize, &s) { AXUIElementSetAttributeValue(ws[i], kAXSizeAttribute as CFString, v) }
    print("已调整 \(name) 窗口[\(i)] -> \(Int(num(3)))x\(Int(num(4)))")

default: print("unknown: \(args[1])"); exit(2)
}

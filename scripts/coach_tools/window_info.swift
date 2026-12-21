import AppKit
import CoreGraphics
import Foundation

// Rebuildable counterpart for the JSON interface used by coach_tools/session.py.
let raw = CGWindowListCopyWindowInfo([.optionAll, .excludeDesktopElements], kCGNullWindowID)
    as? [[String: Any]] ?? []
let windows = raw.compactMap { item -> [String: Any]? in
    guard let owner = item[kCGWindowOwnerName as String] as? String,
          let pid = item[kCGWindowOwnerPID as String] as? NSNumber,
          let id = item[kCGWindowNumber as String] as? NSNumber,
          let bounds = item[kCGWindowBounds as String] as? [String: NSNumber] else {
        return nil
    }
    return [
        "owner": owner, "pid": pid, "id": id, "bounds": bounds,
        "onscreen": (item[kCGWindowIsOnscreen as String] as? NSNumber)?.boolValue ?? false,
        "title": (item[kCGWindowName as String] as? String) ?? ""
    ]
}
let front = NSWorkspace.shared.frontmostApplication?.processIdentifier ?? 0
let data = try JSONSerialization.data(withJSONObject: ["front": Int(front), "windows": windows])
FileHandle.standardOutput.write(data)

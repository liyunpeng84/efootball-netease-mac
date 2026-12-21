#!/usr/bin/env swift
import Foundation
import AppKit
import ImageIO
import Vision

// Read the visible Android screen and use its actual pixel coordinates for taps.
let adb = "/Applications/BlueStacks.app/Contents/MacOS/hd-adb"
let serial = "127.0.0.1:5555"
let package = "com.netease.gl"
let launcher = package + "/.ui.activity.welcome.WelcomeInitActivity"

struct Failure: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

func run(_ path: String, _ args: [String]) throws -> Data {
    let process = Process()
    let output = Pipe()
    process.executableURL = URL(fileURLWithPath: path)
    process.arguments = args
    process.standardOutput = output
    try process.run()
    let data = output.fileHandleForReading.readDataToEndOfFile()
    process.waitUntilExit()
    guard process.terminationStatus == 0 else {
        throw Failure("命令执行失败（退出码 \(process.terminationStatus)）")
    }
    return data
}

func shell(_ args: [String]) throws -> String {
    let data = try run(adb, ["-s", serial, "shell"] + args)
    return String(decoding: data, as: UTF8.self)
}

func foreground() throws -> String {
    let lines = try shell(["dumpsys", "activity", "activities"]).split(separator: "\n")
    return lines.first { $0.contains("topResumedActivity=") }.map(String.init) ?? ""
}

func inDashen() throws -> Bool {
    try foreground().contains(" " + package + "/")
}

func normalized(_ text: String) -> String {
    let simplified = text.applyingTransform(StringTransform("Traditional-Simplified"), reverse: false) ?? text
    return simplified.lowercased().filter { $0.isLetter || $0.isNumber }
}

struct Label {
    let text: String
    let x, y: Int
}

struct Screen {
    let width, height: Int
    let labels: [Label]

    init() throws {
        let png = try run(adb, ["-s", serial, "exec-out", "screencap", "-p"])
        guard let source = CGImageSourceCreateWithData(png as CFData, nil),
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
            throw Failure("安卓截图读取失败")
        }
        let w = image.width, h = image.height
        width = w
        height = h
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.recognitionLanguages = ["zh-Hans", "en-US"]
        request.usesLanguageCorrection = false
        try VNImageRequestHandler(cgImage: image).perform([request])
        labels = (request.results ?? []).compactMap { obs in
            guard let text = obs.topCandidates(1).first?.string else { return nil }
            return Label(text: text, x: Int(obs.boundingBox.midX * Double(w)),
                         y: Int((1 - obs.boundingBox.midY) * Double(h)))
        }.sorted { $0.y < $1.y }
    }

    func find(_ words: String, among candidates: [Label]) throws -> Label {
        let key = normalized(words)
        guard !key.isEmpty else { throw Failure("请输入需要识别的文字") }
        let exact = candidates.filter { normalized($0.text) == key }
        let matches = exact.isEmpty ? candidates.filter { normalized($0.text).contains(key) } : exact
        guard matches.count == 1 else {
            throw Failure("当前屏幕识别到 \(matches.count) 处「\(words)」，请查看屏幕或细化文字")
        }
        return matches[0]
    }

    func buttons(beside title: Label) -> [Label] {
        labels.filter { $0.x > max(title.x, width * 5 / 8) && abs($0.y - title.y) <= height / 32 }
    }

    var downloadAd: Bool {
        let footer = labels.filter { $0.y > height * 3 / 4 }.map { normalized($0.text) }
        let swipeHint = footer.contains { $0.hasSuffix("上滑继续观看") }
        if footer.contains("下载") && (footer.contains("评论") || swipeHint) { return true }
        // 4.29.0 can replace the download button with a progress percentage.
        let progress = labels.contains { $0.y > height * 3 / 4 &&
            $0.text.range(of: #"^\s*\d{1,3}\s*[%％]\s*$"#, options: .regularExpression) != nil }
        return swipeHint && footer.contains("实况足球") && (footer.contains("评论") || progress)
            && labels.contains { $0.y > height * 2 / 3 && normalized($0.text) == "最新版本下载" }
    }

    var clipRewardAcknowledgment: Label? {
        guard labels.contains(where: { normalized($0.text).hasPrefix("获得看视频奖励") }) else { return nil }
        return labels.first { normalized($0.text) == "我知道了" }
    }

    var welfareBoard: Bool {
        let titles = labels.filter { $0.y < height / 9 }
        if titles.contains(where: { normalized($0.text) == "实况足球福利中心" }) { return true }
        let income = titles.first { normalized($0.text).contains("月实况积分收益") }
        let compact = income.map { item in titles.contains {
            $0.x > width * 2 / 3 && abs($0.y - item.y) < width / 16 && normalized($0.text) == "去兑换"
        } } ?? false
        let monthPanel = titles.contains { title in
            let text = normalized(title.text)
            return text.hasPrefix("我的") && text.hasSuffix("月实况积分") &&
                labels.contains { normalized($0.text) == "做任务赚" + String(text.dropFirst(2)) }
        }
        guard compact || monthPanel else { return false }
        return labels.contains { label in
            let text = normalized(label.text)
            return text == "看10个视频" || (text.contains("观看") && text.contains("比赛"))
        }
    }

    func nextClip() throws {
        let x = String(width / 2)
        _ = try shell(["input", "swipe", x, String(height * 73 / 100), x, String(height * 28 / 100), "380"])
    }
}

func tap(_ label: Label) throws {
    guard try inDashen() else { throw Failure("网易大神已离开前台") }
    _ = try shell(["input", "tap", String(label.x), String(label.y)])
    print("已点按「\(label.text)」")
}

func watchMatch(seconds: Int) throws {
    let deadline = ProcessInfo.processInfo.systemUptime + Double(seconds)
    var misses = 0
    while true {
        guard try inDashen() else { throw Failure("网易大神已离开前台，观赛停止") }
        let screen = try Screen()
        let header = screen.labels.filter { $0.y < screen.height / 8 }.map { normalized($0.text) }
        let room = header.contains { $0.contains("实况足球官方") }
        let stopped = screen.labels.contains { label in
            ["直播已结束", "直播已暂停", "播放失败", "重新连接"].contains(normalized(label.text))
        }
        if stopped { throw Failure("直播间提示播放中断，请查看屏幕") }
        if !room {
            misses += 1
            guard misses < 3 else { throw Failure("没有识别到实况足球官方直播间，请查看屏幕") }
            Thread.sleep(forTimeInterval: 1)
            continue
        }
        misses = 0
        let remaining = deadline - ProcessInfo.processInfo.systemUptime
        if remaining <= 0 { break }
        Thread.sleep(forTimeInterval: min(45, remaining))
    }
    _ = try shell(["input", "keyevent", "4"])
    print("已从直播间返回，请在活动任务页核对观赛秒数和领取状态。")
}

func watchClips(count: Int) throws {
    for _ in 0..<count {
        let active = try foreground()
        guard active.contains(" " + package + "/"), active.contains("GlVideoStreamActivityV2") else {
            throw Failure("请先打开「视频福利」的短视频播放器")
        }
        let screen = try Screen()
        if let acknowledgment = screen.clipRewardAcknowledgment {
            try tap(acknowledgment)
            print("已确认看视频奖励，返回福利中心核对实际条数。")
            return
        }
        let text = screen.labels.map { normalized($0.text) }.joined(separator: "\n")
        guard !text.contains("兑换中心"), !text.contains("实况足球福利中心"),
              screen.downloadAd || text.contains("再看") || text.contains("共得60") || text.contains("有爱有趣的评论") else {
            throw Failure("没有识别到短视频播放画面，请查看屏幕")
        }
        try screen.nextClip()
        Thread.sleep(forTimeInterval: 17)
    }
    print("已上滑播放 \(count) 条。请回到福利中心核对「看10个视频」的个数。")
}

// Returning from the match can land on the game circle, not the task list.
func welfarePage() throws -> Screen {
    for _ in 0..<16 {
        let activity = try foreground()
        guard activity.contains(" " + package + "/") else { throw Failure("网易大神已离开前台") }
        let screen = try Screen()
        if screen.welfareBoard {
            return screen
        }
        let labels = screen.labels.map { normalized($0.text) }
        if activity.contains("WelcomeActivity") {
            if labels.contains("人品值") || labels.contains("球员图鉴") {
                let menu = labels.contains("视频福利") ? "视频福利" : "玩必备"
                try tap(screen.find(menu, among: screen.labels))
            }
        } else if activity.contains("GlVideoStreamActivityV2") {
            if let acknowledgment = screen.clipRewardAcknowledgment {
                try tap(acknowledgment)
            } else if labels.contains(where: { $0.contains("兑换中心") || ($0.contains("做任务赚") && $0.contains("实况积分")) }) {
                let x = String(screen.width / 2)
                _ = try shell(["input", "swipe", x, String(screen.height * 89 / 100),
                               x, String(screen.height * 28 / 100), "450"])
            } else if let badge = screen.labels.first(where: { label in
                let words = normalized(label.text)
                return label.x > screen.width * 86 / 100 && label.y > screen.height * 15 / 100
                    && label.y < screen.height * 22 / 100
                    && (words == "再看" || words == "198" || (Int(words) != nil && label.x < screen.width * 95 / 100))
            }) {
                try tap(badge)
            } else if screen.downloadAd {
                try screen.nextClip()
            }
        }
        Thread.sleep(forTimeInterval: 1)
    }
    throw Failure("未能展开视频福利面板，请查看播放器右上角")
}

// The list can reorder completed tasks and the requested row may be below the fold.
func weeklyRow() throws -> (seconds: Int, button: Label) {
    var screen = try welfarePage()
    for direction in [1, 1, 1, -1, -1, -1, -1, 0] {
        if let title = screen.labels.first(where: { normalized($0.text).contains("每周观看45分钟比赛") }) {
            let counts = screen.labels.filter { $0.x < screen.width * 3 / 4 &&
                $0.y >= title.y && $0.y - title.y < screen.height / 14 }
            let buttons = screen.buttons(beside: title).filter {
                ["去完成", "领奖励", "已完成"].contains(normalized($0.text))
            }
            for label in counts {
                let clean = label.text.replacingOccurrences(of: " ", with: "").replacingOccurrences(of: "／", with: "/")
                if let range = clean.range(of: #"[0-9]+/2700(?![0-9])"#, options: .regularExpression),
                   let part = clean[range].split(separator: "/").first, let seconds = Int(part),
                   seconds <= 2700, buttons.count == 1 {
                    return (seconds, buttons[0])
                }
            }
        }
        if direction == 0 { break }
        let x = String(screen.width / 2)
        let top = String(screen.height * 36 / 100)
        let bottom = String(screen.height * 69 / 100)
        _ = try shell(["input", "swipe", x, direction > 0 ? bottom : top,
                       x, direction > 0 ? top : bottom, "450"])
        Thread.sleep(forTimeInterval: 0.65)
        screen = try welfarePage()
    }
    throw Failure("未能同时读到周任务、秒数及其按钮，请查看任务页")
}

func completeWeek() throws {
    var previous: Int?
    var stalled = 0
    var claimed = false
    while true {
        let row = try weeklyRow()
        let state = normalized(row.button.text)
        print("每周观赛 \(row.seconds)/2700 秒，\(row.button.text)")
        fflush(stdout)
        if row.seconds == 2700 && state == "已完成" { return }
        if row.seconds == 2700 && state == "领奖励" && !claimed {
            try tap(row.button)
            claimed = true
            Thread.sleep(forTimeInterval: 2)
            continue
        }
        guard row.seconds < 2700, state == "去完成" else {
            throw Failure("周任务当前状态需要重新核对")
        }
        stalled = previous == row.seconds ? stalled + 1 : 0
        guard stalled < 2 else { throw Failure("连续两次返回后秒数没有增加，请检查直播间") }
        previous = row.seconds
        try tap(row.button)
        // The full-screen welfare page stays visible briefly while the native live room opens.
        var live = false
        for _ in 0..<15 {
            if try foreground().contains(package + "/.plugin.runtime.cc.PluginSingleTask2ProxyActivity") {
                live = true
                break
            }
            Thread.sleep(forTimeInterval: 1)
        }
        guard live else { throw Failure("活动按钮未打开官方直播间") }
        Thread.sleep(forTimeInterval: 2)
        let interval = stalled > 0 ? 90 : min(600, max(60, 2700 - row.seconds + 20))
        try watchMatch(seconds: interval)
        Thread.sleep(forTimeInterval: 2)
    }
}

func main(_ args: [String]) throws {
    let usage = "dashen_ui.swift open | read | tap 文字 | row 任务文字 按钮文字 | match 秒数 | clips 条数 | board | weekly"
    guard let action = args.first, ["open", "read", "tap", "row", "match", "clips", "board", "weekly"].contains(action) else {
        throw Failure(usage)
    }
    if action == "open" {
        let running = NSWorkspace.shared.runningApplications.contains {
            $0.bundleURL?.path == "/Applications/BlueStacks.app"
        }
        if !running { _ = try run("/usr/bin/open", ["-g", "-a", "BlueStacks"]) }
        let deadline = Date().addingTimeInterval(75)
        repeat {
            _ = try? run(adb, ["connect", serial])
            if let ready = try? shell(["getprop", "sys.boot_completed"]),
               ready.trimmingCharacters(in: .whitespacesAndNewlines) == "1" {
                if try !inDashen() {
                    _ = try shell(["am", "start", "-a", "android.intent.action.MAIN",
                                   "-c", "android.intent.category.LAUNCHER", "-f", "0x10200000", "-n", launcher])
                }
                return
            }
            Thread.sleep(forTimeInterval: 2)
        } while Date() < deadline
        throw Failure("蓝叠未在 75 秒内就绪")
    }

    _ = try run(adb, ["connect", serial])
    guard try inDashen() else { throw Failure("请先打开网易大神") }
    if action == "match" {
        guard args.count == 2, let seconds = Int(args[1]), seconds > 0 else { throw Failure(usage) }
        try watchMatch(seconds: seconds)
        return
    }
    if action == "clips" {
        guard args.count == 2, let count = Int(args[1]), (1...10).contains(count) else { throw Failure(usage) }
        try watchClips(count: count)
        return
    }
    if action == "weekly" && args.count == 1 {
        try completeWeek()
        return
    }
    if action == "board" && args.count == 1 {
        _ = try welfarePage()
        return
    }
    let screen = try Screen()
    switch (action, args.count) {
    case ("read", 1):
        for label in screen.labels {
            print("\(label.x)\t\(label.y)\t\(label.text)")
        }
    case ("tap", 2):
        try tap(screen.find(args[1], among: screen.labels))
    case ("row", 3):
        let title = try screen.find(args[1], among: screen.labels.filter { $0.x < screen.width * 3 / 4 })
        let buttons = screen.buttons(beside: title).filter { normalized($0.text) == normalized(args[2]) }
        try tap(screen.find(args[2], among: buttons))
    default:
        throw Failure(usage)
    }
}

do {
    try main(Array(CommandLine.arguments.dropFirst()))
} catch {
    FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
    exit(1)
}

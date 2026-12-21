// ocr.swift — 用 macOS Vision 框架识别截图中的文字（支持中英文）
// 用法: ocr <图片路径> [--json]
// 输出: 每行 "x y w h<TAB>文本"（x/y/w/h 为图片像素坐标，左上为原点）
import Foundation
import Vision
import AppKit

let args = CommandLine.arguments
guard args.count > 1 else {
    FileHandle.standardError.write("用法: ocr <图片路径> [--json]\n".data(using: .utf8)!)
    exit(1)
}
let path = args[1]
let asJSON = args.contains("--json")

guard let img = NSImage(contentsOfFile: path),
      let tiff = img.tiffRepresentation,
      let bmp = NSBitmapImageRep(data: tiff),
      let cg = bmp.cgImage else {
    FileHandle.standardError.write("无法读取图片: \(path)\n".data(using: .utf8)!)
    exit(2)
}

let W = Double(cg.width)
let H = Double(cg.height)

let req = VNRecognizeTextRequest()
req.recognitionLevel = .accurate
req.recognitionLanguages = ["zh-Hans", "en-US"]
req.usesLanguageCorrection = false

let handler = VNImageRequestHandler(cgImage: cg, options: [:])
do {
    try handler.perform([req])
} catch {
    FileHandle.standardError.write("OCR 失败: \(error)\n".data(using: .utf8)!)
    exit(3)
}

struct Item: Codable {
    let text: String
    let x: Double
    let y: Double
    let w: Double
    let h: Double
    let conf: Double
}

var items: [Item] = []
for obs in (req.results ?? []) {
    guard let c = obs.topCandidates(1).first else { continue }
    let bb = obs.boundingBox
    // Vision 原点在左下，转成左上原点的像素坐标
    let x = bb.minX * W
    let y = (1.0 - bb.maxY) * H
    let w = bb.width * W
    let h = bb.height * H
    items.append(Item(text: c.string, x: x, y: y, w: w, h: h, conf: Double(c.confidence)))
}

if asJSON {
    let enc = JSONEncoder()
    enc.outputFormatting = [.withoutEscapingSlashes]
    if let data = try? enc.encode(items) {
        print(String(data: data, encoding: .utf8)!)
    }
} else {
    for it in items {
        print(String(format: "%.0f %.0f %.0f %.0f\t%@", it.x, it.y, it.w, it.h, it.text))
    }
}

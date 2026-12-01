// ll-ocr: OCR with the macOS Vision framework (LocalLingua).
//
//   ll-ocr [--lang ja,en] [--pages 1,3-5] [--dpi 300] FILE.pdf|IMAGE...
//
// Output: one JSON object per page/image on stdout:
//   {"source":"file.pdf","page":1,"width":..,"height":..,
//    "lines":[{"text":"...","confidence":0.98,"x":..,"y":..,"w":..,"h":..}]}
// Coordinates are normalized (0-1) with the origin at the top left.
// Lines are in reading order (top to bottom, then left to right).
// Runs fully offline.

import AppKit
import Foundation
import PDFKit
import Vision

struct Line: Encodable {
    let text: String
    let confidence: Float
    let x: Double, y: Double, w: Double, h: Double
}

struct PageResult: Encodable {
    let source: String
    let page: Int
    let width: Int
    let height: Int
    let lines: [Line]
}

func fail(_ msg: String) -> Never {
    FileHandle.standardError.write((msg + "\n").data(using: .utf8)!)
    exit(1)
}

func parsePages(_ spec: String) -> Set<Int> {
    var out = Set<Int>()
    for part in spec.split(separator: ",") {
        let bounds = part.split(separator: "-").compactMap { Int($0.trimmingCharacters(in: .whitespaces)) }
        if bounds.count == 1 { out.insert(bounds[0]) }
        else if bounds.count == 2, bounds[0] <= bounds[1] { for p in bounds[0]...bounds[1] { out.insert(p) } }
    }
    return out
}

func recognize(_ image: CGImage, languages: [String]) throws -> [Line] {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = true
    request.recognitionLanguages = languages
    let handler = VNImageRequestHandler(cgImage: image, options: [:])
    try handler.perform([request])
    let obs = request.results ?? []
    var lines: [Line] = obs.compactMap { o in
        guard let cand = o.topCandidates(1).first else { return nil }
        let b = o.boundingBox  // normalized, origin bottom-left
        return Line(text: cand.string, confidence: cand.confidence,
                    x: Double(b.minX), y: Double(1 - b.maxY), w: Double(b.width), h: Double(b.height))
    }
    // reading order: rows (by y, tolerance half a line height) then x
    lines.sort { a, c in
        let tol = min(a.h, c.h) * 0.5
        if abs(a.y - c.y) > tol { return a.y < c.y }
        return a.x < c.x
    }
    return lines
}

func render(page: PDFPage, dpi: Double) -> CGImage? {
    let box = page.bounds(for: .mediaBox)
    let scale = dpi / 72.0
    let w = Int(box.width * scale), h = Int(box.height * scale)
    guard let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                              space: CGColorSpaceCreateDeviceRGB(),
                              bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return nil }
    ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
    ctx.fill(CGRect(x: 0, y: 0, width: w, height: h))
    ctx.scaleBy(x: scale, y: scale)
    ctx.translateBy(x: -box.minX, y: -box.minY)
    page.draw(with: .mediaBox, to: ctx)
    return ctx.makeImage()
}

var languages = ["ja", "en"]
var pages: Set<Int>? = nil
var dpi = 300.0
var files: [String] = []
var args = Array(CommandLine.arguments.dropFirst())
while !args.isEmpty {
    let a = args.removeFirst()
    switch a {
    case "--lang": languages = (args.isEmpty ? "" : args.removeFirst()).split(separator: ",").map(String.init)
    case "--pages": pages = parsePages(args.isEmpty ? "" : args.removeFirst())
    case "--dpi": dpi = Double(args.isEmpty ? "" : args.removeFirst()) ?? 300
    case "-h", "--help":
        print("usage: ll-ocr [--lang ja,en] [--pages 1,3-5] [--dpi 300] FILE.pdf|IMAGE...")
        exit(0)
    default: files.append(a)
    }
}
if files.isEmpty { fail("no input files") }

let encoder = JSONEncoder()
func emit(_ r: PageResult) {
    let data = try! encoder.encode(r)
    FileHandle.standardOutput.write(data)
    FileHandle.standardOutput.write("\n".data(using: .utf8)!)
}

for path in files {
    let url = URL(fileURLWithPath: path)
    let name = url.lastPathComponent
    if url.pathExtension.lowercased() == "pdf" {
        guard let doc = PDFDocument(url: url) else { fail("cannot open PDF: \(name)") }
        for i in 0..<doc.pageCount {
            let no = i + 1
            if let p = pages, !p.contains(no) { continue }
            guard let page = doc.page(at: i), let img = render(page: page, dpi: dpi) else {
                fail("cannot render page \(no) of \(name)")
            }
            do {
                emit(PageResult(source: name, page: no, width: img.width, height: img.height,
                                lines: try recognize(img, languages: languages)))
            } catch { fail("OCR failed on page \(no) of \(name): \(error)") }
        }
    } else {
        guard let nsimg = NSImage(contentsOf: url),
              let img = nsimg.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
            fail("cannot open image: \(name)")
        }
        do {
            emit(PageResult(source: name, page: 1, width: img.width, height: img.height,
                            lines: try recognize(img, languages: languages)))
        } catch { fail("OCR failed on \(name): \(error)") }
    }
}

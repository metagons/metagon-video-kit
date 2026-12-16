// Text in images with Apple Vision, one line per text found:
//   <file>\t<text>\t<confidence>\t<centre x, 0 left to 1 right>\t<centre y, 0 top to 1 bottom>
// Built once by check_post_video.py, same pattern as face_track.swift.
import Foundation
import Vision
import AppKit
for path in CommandLine.arguments.dropFirst() {
  guard let img = NSImage(contentsOfFile: path), let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { continue }
  let req = VNRecognizeTextRequest()
  req.recognitionLevel = .accurate
  req.usesLanguageCorrection = true
  try? VNImageRequestHandler(cgImage: cg, options: [:]).perform([req])
  for o in (req.results ?? []) {
    if let c = o.topCandidates(1).first { print("\(path)\t\(c.string)\t\(c.confidence)\t\(o.boundingBox.midX)\t\(1 - o.boundingBox.midY)") }
  }
}

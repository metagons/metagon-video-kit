// Face landmarks with Apple Vision, one line per jpg in a folder:
//   <file> face x y w h chin mouthB conf   (pixels of that jpg, y down; one "face" block per face)
// Built once by setup.sh.
import Foundation
import Vision
import AppKit
let dir = CommandLine.arguments[1]
let files = try! FileManager.default.contentsOfDirectory(atPath: dir).filter { $0.hasSuffix(".jpg") }.sorted()
for f in files {
  let url = URL(fileURLWithPath: dir + "/" + f)
  guard let img = NSImage(contentsOf: url), let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { continue }
  let W = Double(cg.width), H = Double(cg.height)
  let req = VNDetectFaceLandmarksRequest()
  try? VNImageRequestHandler(cgImage: cg, options: [:]).perform([req])
  var out = f
  for o in (req.results ?? []) {
    let bb = o.boundingBox
    var chin = (1 - bb.minY) * H, mouthB = -1.0
    if let c = o.landmarks?.faceContour {
      chin = c.pointsInImage(imageSize: CGSize(width: W, height: H)).map { H - Double($0.y) }.max() ?? chin
    }
    if let m = o.landmarks?.outerLips {
      mouthB = m.pointsInImage(imageSize: CGSize(width: W, height: H)).map { H - Double($0.y) }.max() ?? -1
    }
    out += String(format: " face %.0f %.0f %.0f %.0f %.0f %.0f %.2f", bb.minX * W, (1 - bb.maxY) * H, bb.width * W, bb.height * H, chin, mouthB, Double(o.confidence))
  }
  print(out)
}

import CoreGraphics
import Foundation
import Vision

// Each input image is packed, top-down 8-bit gray. The output is one list of
// normalized top-left rectangles per image, in the same order.
func detectFaces() throws -> [[[Double]]] {
    guard CommandLine.arguments.count == 3,
          let width = Int(CommandLine.arguments[1]), width > 0,
          let height = Int(CommandLine.arguments[2]), height > 0 else {
        throw CocoaError(.coderInvalidValue)
    }
    let pixels = FileHandle.standardInput.readDataToEndOfFile()
    let length = width * height
    guard pixels.count % length == 0 else { throw CocoaError(.coderInvalidValue) }
    var frames: [[[Double]]] = []
    for offset in stride(from: 0, to: pixels.count, by: length) {
        let frame = pixels.subdata(in: offset..<(offset + length))
        guard let provider = CGDataProvider(data: frame as CFData),
              let image = CGImage(width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 8,
                                  bytesPerRow: width, space: CGColorSpaceCreateDeviceGray(),
                                  bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.none.rawValue),
                                  provider: provider, decode: nil, shouldInterpolate: false,
                                  intent: .defaultIntent) else { throw CocoaError(.coderInvalidValue) }
        let request = VNDetectFaceRectanglesRequest()
        try VNImageRequestHandler(cgImage: image).perform([request])
        frames.append((request.results ?? []).map { face in
            let box = face.boundingBox
            return [Double(box.minX), Double(1 - box.maxY), Double(box.maxX), Double(1 - box.minY)]
        })
    }
    return frames
}

do {
    print(String(decoding: try JSONSerialization.data(withJSONObject: detectFaces()), as: UTF8.self))
} catch {
    FileHandle.standardError.write(Data("Vision: \(error)\n".utf8))
    exit(1)
}

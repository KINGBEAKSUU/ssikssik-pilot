import Foundation
import JetlinkRegistry
import Testing
@testable import JetlinkServer

struct TrtSpaceTests {
  @Test func oldestFirst() throws {
    let fm = FileManager.default
    let root = fm.temporaryDirectory.appending(path: UUID().uuidString)
    defer { try? fm.removeItem(at: root) }
    let store = EngineCache(layout: CacheLayout(root: root), tag: "trt10.test", suffix: ".plan", backend: "trt")
    let hashes = (0..<45).map { String(format: "%016x", $0) + String(repeating: "a", count: 48) }
    for (i, sha) in hashes.enumerated() {
      let entry = try store.entry(sha)
      try Data(repeating: 1, count: 4096).write(to: entry.path)
      try fm.setAttributes([.modificationDate: Date(timeIntervalSince1970: Double(i + 1))], ofItemAtPath: entry.path.path)
      try JSONSerialization.data(withJSONObject: ["spec": ["sha256": sha]]).write(to: entry.metaPath)
    }
    let source = try store.layout.modelPath(sha256: hashes[2])
    try Data([1]).write(to: source)
    let link = try store.entry(hashes[1])
    try fm.removeItem(at: link.path)
    try fm.createSymbolicLink(at: link.path, withDestinationURL: source)
    func check(_ free: () -> Int64?) throws {
      try TrtSpace.reserve(store: store, modelBytes: 4096, protected: [hashes[0]], free: free)
    }
    let target = TrtSpace.reserveBytes + 4096
    try check { target }
    #expect(throws: (any Error).self) { try check { nil } }
    #expect(throws: (any Error).self) { try check { 0 } }
    #expect(store.inventory() == hashes)
    var readings = [target - 5000, target - 904, target].makeIterator()
    try check { readings.next() }
    #expect(store.inventory() == hashes.filter { $0 != hashes[2] && $0 != hashes[3] })
    #expect(fm.fileExists(atPath: source.path))
    let removed = try store.entry(hashes[2])
    #expect(!fm.fileExists(atPath: removed.path.path))
    #expect(!fm.fileExists(atPath: removed.metaPath.path))
    #expect(throws: (any Error).self) { try check { target - 1 } }
    #expect(store.inventory().count == 42)
  }
}

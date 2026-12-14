import Foundation
import JetlinkRegistry

/// Called by the single build worker, after ONNX validation and before TensorRT.
enum TrtSpace {
  static let reserveBytes: Int64 = 8_000_000_000

  static func reserve(store: EngineCache, modelBytes: Int64, protected: Set<String>, free: () -> Int64?) throws {
    guard modelBytes > 0, modelBytes <= Int64.max - reserveBytes else {
      throw HostError.failed("invalid TensorRT model size")
    }
    let target = reserveBytes + modelBytes
    func available() throws -> Int64 {
      guard let bytes = free(), bytes >= 0 else { throw HostError.failed("cannot read free TensorRT cache space") }
      return bytes
    }
    var remaining = try available()
    guard remaining < target else { return }

    // Only matching plan/metadata pairs. Never recursively remove a directory,
    // follow a link, or count a hard-linked plan as reclaimable space.
    let fm = FileManager.default
    func regular(_ url: URL) -> [FileAttributeKey: Any]? {
      guard let info = try? fm.attributesOfItem(atPath: url.path),
        info[.type] as? FileAttributeType == .typeRegular,
        (info[.referenceCount] as? NSNumber)?.intValue == 1 else { return nil }
      return info
    }
    var candidates: [(entry: CacheEntry, date: Date)] = []
    var reclaimable: Int64 = 0
    for sha in store.inventory() where !protected.contains(sha) {
      let entry = try store.entry(sha)
      guard let attrs = regular(entry.path), regular(entry.metaPath) != nil,
        let date = attrs[.modificationDate] as? Date,
        let bytes = (attrs[.size] as? NSNumber)?.int64Value, bytes > 0 else { continue }
      candidates.append((entry, date))
      reclaimable += bytes
    }
    guard reclaimable >= target - remaining else {
      throw HostError.failed("insufficient TensorRT cache space: need \(target), free \(remaining), reclaimable \(reclaimable)")
    }
    for (entry, _) in candidates.sorted(by: { $0.date < $1.date }) {
      try fm.removeItem(at: entry.path)
      try fm.removeItem(at: entry.metaPath)
      let now = try available()
      if now >= target { return }
      guard now > remaining else { throw HostError.failed("no SSD space recovered after removing a TensorRT plan") }
      remaining = now
    }
    throw HostError.failed("insufficient SSD space for TensorRT build")
  }
}

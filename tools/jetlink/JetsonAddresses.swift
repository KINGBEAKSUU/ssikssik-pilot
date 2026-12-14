#if os(Linux) || os(macOS)
  import Foundation
  #if os(Linux)
    import Glibc
  #else
    import Darwin
  #endif

  // Used only by the telemetry worker, never by the inference thread.
  struct JetsonAddresses {
    private var nextRead = -Double.infinity
    private var addresses: [String] = []

    static func usable(_ name: String, _ ip: String) -> Bool {
      guard ["wl", "eth", "en"].contains(where: { name.hasPrefix($0) }) else { return false }
      let parts = ip.split(separator: ".", omittingEmptySubsequences: false)
      guard parts.count == 4, parts.allSatisfy({ UInt8($0) != nil }), let first = UInt8(parts[0]) else { return false }
      return first > 0 && first < 224 && first != 127 && !ip.hasPrefix("169.254.")
    }

    static func current() -> [String] {
      var head: UnsafeMutablePointer<ifaddrs>?
      guard getifaddrs(&head) == 0, let first = head else { return [] }
      defer { freeifaddrs(first) }
      var found: [String] = []
      var cursor = head
      while let entry = cursor?.pointee {
        cursor = entry.ifa_next
        guard let addr = entry.ifa_addr, Int32(addr.pointee.sa_family) == AF_INET,
          entry.ifa_flags & UInt32(IFF_UP) != 0, entry.ifa_flags & UInt32(IFF_RUNNING) != 0 else { continue }
        var raw = addr.withMemoryRebound(to: sockaddr_in.self, capacity: 1) { $0.pointee.sin_addr }
        var buffer = [CChar](repeating: 0, count: Int(INET_ADDRSTRLEN))
        guard inet_ntop(AF_INET, &raw, &buffer, socklen_t(INET_ADDRSTRLEN)) != nil else { continue }
        let name = String(cString: entry.ifa_name)
        let ip = String(decoding: buffer.prefix { $0 != 0 }.map { UInt8(bitPattern: $0) }, as: UTF8.self)
        if usable(name, ip), !found.contains(ip) {
          found.insert(ip, at: name.hasPrefix("wl") ? 0 : found.count)
        }
      }
      return Array(found.prefix(4))
    }

    mutating func read(at now: Double, source: () -> [String] = JetsonAddresses.current) -> [String] {
      if now >= nextRead {
        addresses = source()
        nextRead = now + 1
      }
      return addresses
    }
  }
#endif

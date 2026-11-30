import Foundation

// Models for the public catalog endpoints: /health, /chains, /cities, /stores.
// JSON keys are snake_case and mapped explicitly through CodingKeys.

/// Store channel: a physical branch or an online shop.
enum StoreChannel: String, Codable, CaseIterable, Hashable, Sendable, Identifiable {
    case store
    case online

    var id: String { rawValue }

    /// Hebrew label for UI.
    var title: String {
        switch self {
        case .store: return "בסניף"
        case .online: return "באתר"
        }
    }

    init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self = StoreChannel(rawValue: raw.lowercased()) ?? .store
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(rawValue)
    }
}

/// `GET /v1/health`
struct HealthStatus: Codable, Hashable, Sendable {
    var status: String
    var db: Bool
    var lastIngestAt: Date?

    enum CodingKeys: String, CodingKey {
        case status
        case db
        case lastIngestAt = "last_ingest_at"
    }

    var isOK: Bool { status == "ok" && db }
}

/// `GET /v1/chains` element.
struct Chain: Codable, Hashable, Sendable, Identifiable {
    var id: Int
    var slug: String
    var chainCode: String
    var nameHe: String
    var storeCount: Int

    enum CodingKeys: String, CodingKey {
        case id
        case slug
        case chainCode = "chain_code"
        case nameHe = "name_he"
        case storeCount = "store_count"
    }
}

extension Chain {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(Int.self, forKey: .id)
        slug = try c.decodeIfPresent(String.self, forKey: .slug) ?? ""
        chainCode = try c.decodeIfPresent(String.self, forKey: .chainCode) ?? ""
        nameHe = try c.decodeIfPresent(String.self, forKey: .nameHe) ?? ""
        storeCount = try c.decodeIfPresent(Int.self, forKey: .storeCount) ?? 0
    }
}

/// `GET /v1/cities` element.
struct City: Codable, Hashable, Sendable, Identifiable {
    var code: Int
    var nameHe: String
    var lat: Double?
    var lon: Double?
    var storeCount: Int

    var id: Int { code }

    enum CodingKeys: String, CodingKey {
        case code
        case nameHe = "name_he"
        case lat
        case lon
        case storeCount = "store_count"
    }

    var coordinate: Coordinate? {
        guard let lat, let lon else { return nil }
        return Coordinate(latitude: lat, longitude: lon)
    }
}

extension City {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        code = try c.decode(Int.self, forKey: .code)
        nameHe = try c.decode(String.self, forKey: .nameHe)
        lat = try c.decodeIfPresent(Double.self, forKey: .lat)
        lon = try c.decodeIfPresent(Double.self, forKey: .lon)
        storeCount = try c.decodeIfPresent(Int.self, forKey: .storeCount) ?? 0
    }
}

/// A store (branch or online shop). Shared by /stores, product prices and basket.
struct Store: Codable, Hashable, Sendable, Identifiable {
    var id: Int
    var chainId: Int
    var chainName: String
    var storeCode: String
    var name: String
    var city: String?
    var address: String?
    var channel: StoreChannel
    var lat: Double?
    var lon: Double?
    /// Where `lat`/`lon` come from: "address" (geocoded store address) or "city" (the city's
    /// centre). nil while the API does not send it; the location is then treated as
    /// city-level, which is what every store geom is today.
    var geomSource: String?
    /// Distance from the query location; nil for online stores or city-less queries.
    var distanceKm: Double?

    enum CodingKeys: String, CodingKey {
        case id
        case chainId = "chain_id"
        case chainName = "chain_name"
        case storeCode = "store_code"
        case name
        case city
        case address
        case channel
        case lat
        case lon
        case geomSource = "geom_source"
        case distanceKm = "distance_km"
    }

    var isOnline: Bool { channel == .online }

    var coordinate: Coordinate? {
        guard let lat, let lon else { return nil }
        return Coordinate(latitude: lat, longitude: lon)
    }

    /// True only when `lat`/`lon` are the store's own geocoded address.
    var hasPreciseLocation: Bool { geomSource == "address" && coordinate != nil }

    /// Distance text for the UI: exact for address-level locations, "כ־12 ק״מ" for
    /// city-level ones and nil when a city-level distance is too small to mean anything.
    var distanceText: String? {
        guard !isOnline else { return nil }
        return DistanceFormatter.string(km: distanceKm, approximate: !hasPreciseLocation)
    }

    /// VoiceOver text for `distanceText`.
    var distanceAccessibilityText: String? {
        guard !isOnline else { return nil }
        return DistanceFormatter.accessibilityLabel(km: distanceKm, approximate: !hasPreciseLocation)
    }

    /// "שופרסל · דיל ירושלים" style title.
    var displayName: String {
        if name.isEmpty { return chainName }
        if name.hasPrefix(chainName) { return name }
        return "\(chainName) · \(name)"
    }
}

extension Store {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(Int.self, forKey: .id)
        chainId = try c.decode(Int.self, forKey: .chainId)
        chainName = try c.decodeIfPresent(String.self, forKey: .chainName) ?? ""
        storeCode = try c.decodeIfPresent(String.self, forKey: .storeCode) ?? ""
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? ""
        city = try c.decodeIfPresent(String.self, forKey: .city)
        address = try c.decodeIfPresent(String.self, forKey: .address)
        channel = try c.decodeIfPresent(StoreChannel.self, forKey: .channel) ?? .store
        lat = try c.decodeIfPresent(Double.self, forKey: .lat)
        lon = try c.decodeIfPresent(Double.self, forKey: .lon)
        geomSource = try c.decodeIfPresent(String.self, forKey: .geomSource)
        distanceKm = try c.decodeIfPresent(Double.self, forKey: .distanceKm)
    }
}

/// A WGS84 coordinate (Sendable replacement for CLLocationCoordinate2D).
struct Coordinate: Codable, Hashable, Sendable {
    var latitude: Double
    var longitude: Double
}

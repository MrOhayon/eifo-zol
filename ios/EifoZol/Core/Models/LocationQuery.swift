import Foundation

/// The shared location filter of the API (contracts §5):
/// `lat`/`lon` (wins when set) or `city` (Hebrew name), `radius_km`, `channels`.
/// GET endpoints send it as query items; POST bodies embed the same fields.
struct LocationQuery: Hashable, Sendable {
    var coordinate: Coordinate?
    var city: String?
    var radiusKm: Double?
    /// Empty = server default (both channels).
    var channels: [StoreChannel]

    init(
        coordinate: Coordinate? = nil,
        city: String? = nil,
        radiusKm: Double? = nil,
        channels: [StoreChannel] = []
    ) {
        self.coordinate = coordinate
        self.city = city
        self.radiusKm = radiusKm
        self.channels = channels
    }

    /// No location at all: the server searches every store.
    static let anywhere = LocationQuery()

    var hasPlace: Bool { coordinate != nil || !(city ?? "").isEmpty }

    /// Channels in a stable order ("store,online").
    var orderedChannels: [StoreChannel] {
        StoreChannel.allCases.filter { channels.contains($0) }
    }

    var queryItems: [URLQueryItem] {
        var items: [URLQueryItem] = []
        if let coordinate {
            items.append(URLQueryItem(name: "lat", value: Self.coordinateString(coordinate.latitude)))
            items.append(URLQueryItem(name: "lon", value: Self.coordinateString(coordinate.longitude)))
        } else if let city, !city.isEmpty {
            items.append(URLQueryItem(name: "city", value: city))
        }
        if let radiusKm {
            items.append(URLQueryItem(name: "radius_km", value: Self.radiusString(radiusKm)))
        }
        let ordered = orderedChannels
        if !ordered.isEmpty {
            items.append(URLQueryItem(name: "channels", value: ordered.map(\.rawValue).joined(separator: ",")))
        }
        return items
    }

    private enum BodyKeys: String, CodingKey {
        case lat
        case lon
        case city
        case radiusKm = "radius_km"
        case channels
    }

    /// Writes `lat`, `lon`, `city`, `radius_km`, `channels` into the encoder's top-level object.
    func encodeBodyFields(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: BodyKeys.self)
        if let coordinate {
            try c.encode(coordinate.latitude, forKey: .lat)
            try c.encode(coordinate.longitude, forKey: .lon)
        } else if let city, !city.isEmpty {
            try c.encode(city, forKey: .city)
        }
        if let radiusKm {
            if radiusKm.rounded() == radiusKm, abs(radiusKm) < 1_000_000 {
                try c.encode(Int(radiusKm), forKey: .radiusKm)
            } else {
                try c.encode(radiusKm, forKey: .radiusKm)
            }
        }
        let ordered = orderedChannels
        if !ordered.isEmpty {
            try c.encode(ordered.map(\.rawValue), forKey: .channels)
        }
    }

    static func coordinateString(_ value: Double) -> String {
        String(format: "%.6f", locale: Locale(identifier: "en_US_POSIX"), value)
    }

    /// "10" for whole numbers (works whether the server types radius as int or float), else "7.5".
    static func radiusString(_ value: Double) -> String {
        if value.rounded() == value, abs(value) < 1_000_000 {
            return String(Int(value))
        }
        return String(value)
    }
}

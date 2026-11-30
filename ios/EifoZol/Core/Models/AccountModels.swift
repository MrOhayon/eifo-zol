import Foundation

// Models for device auth, /me, /favorites and /lists.

/// `POST /v1/auth/device` response.
struct DeviceAuthResponse: Codable, Hashable, Sendable {
    var token: String
    var userId: String

    enum CodingKeys: String, CodingKey {
        case token
        case userId = "user_id"
    }
}

extension DeviceAuthResponse {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        token = try c.decode(String.self, forKey: .token)
        userId = try c.decodeFlexibleID(forKey: .userId)
    }
}

/// `GET /v1/me` / `PATCH /v1/me` response.
struct UserProfile: Codable, Hashable, Sendable, Identifiable {
    var id: String
    var homeCity: String?
    var homeLat: Double?
    var homeLon: Double?
    var radiusKm: Double?
    var clubChains: [Int]
    var channels: [StoreChannel]

    enum CodingKeys: String, CodingKey {
        case id
        case homeCity = "home_city"
        case homeLat = "home_lat"
        case homeLon = "home_lon"
        case radiusKm = "radius_km"
        case clubChains = "club_chains"
        case channels
    }
}

extension UserProfile {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeFlexibleID(forKey: .id)
        homeCity = try c.decodeIfPresent(String.self, forKey: .homeCity)
        homeLat = try c.decodeIfPresent(Double.self, forKey: .homeLat)
        homeLon = try c.decodeIfPresent(Double.self, forKey: .homeLon)
        radiusKm = try c.decodeIfPresent(Double.self, forKey: .radiusKm)
        clubChains = try c.decodeIfPresent([Int].self, forKey: .clubChains) ?? []
        channels = try c.decodeIfPresent([StoreChannel].self, forKey: .channels) ?? StoreChannel.allCases
    }
}

/// `PATCH /v1/me` body. Only non-nil fields are sent, except `home_city` when
/// `clearsHomeCity` is set: a nil `homeCity` is then sent as an explicit `null`, which the
/// server reads as "clear the saved city" (an omitted key leaves it unchanged).
struct UserProfileUpdate: Encodable, Hashable, Sendable {
    var homeCity: String?
    var homeLat: Double?
    var homeLon: Double?
    var radiusKm: Double?
    var clubChains: [Int]?
    var channels: [StoreChannel]?
    /// Send `"home_city": null` when `homeCity` is nil (the settings mirror always does,
    /// so clearing the city in the app also clears it in the server profile).
    var clearsHomeCity: Bool

    init(
        homeCity: String? = nil,
        homeLat: Double? = nil,
        homeLon: Double? = nil,
        radiusKm: Double? = nil,
        clubChains: [Int]? = nil,
        channels: [StoreChannel]? = nil,
        clearsHomeCity: Bool = false
    ) {
        self.homeCity = homeCity
        self.homeLat = homeLat
        self.homeLon = homeLon
        self.radiusKm = radiusKm
        self.clubChains = clubChains
        self.channels = channels
        self.clearsHomeCity = clearsHomeCity
    }

    enum CodingKeys: String, CodingKey {
        case homeCity = "home_city"
        case homeLat = "home_lat"
        case homeLon = "home_lon"
        case radiusKm = "radius_km"
        case clubChains = "club_chains"
        case channels
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        if let homeCity {
            try c.encode(homeCity, forKey: .homeCity)
        } else if clearsHomeCity {
            try c.encodeNil(forKey: .homeCity)
        }
        try c.encodeIfPresent(homeLat, forKey: .homeLat)
        try c.encodeIfPresent(homeLon, forKey: .homeLon)
        if let radiusKm {
            if radiusKm.rounded() == radiusKm, abs(radiusKm) < 1_000_000 {
                try c.encode(Int(radiusKm), forKey: .radiusKm)
            } else {
                try c.encode(radiusKm, forKey: .radiusKm)
            }
        }
        try c.encodeIfPresent(clubChains, forKey: .clubChains)
        try c.encodeIfPresent(channels, forKey: .channels)
    }
}

/// `GET /v1/favorites` element.
struct Favorite: Codable, Hashable, Sendable, Identifiable {
    var barcode: String
    var nameHe: String
    var targetPrice: Decimal?
    var currentMinPrice: Decimal?
    var belowTarget: Bool

    var id: String { barcode }

    enum CodingKeys: String, CodingKey {
        case barcode
        case nameHe = "name_he"
        case targetPrice = "target_price"
        case currentMinPrice = "current_min_price"
        case belowTarget = "below_target"
    }
}

extension Favorite {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        barcode = try c.decode(String.self, forKey: .barcode)
        nameHe = try c.decodeIfPresent(String.self, forKey: .nameHe) ?? ""
        targetPrice = try c.decodeDecimalIfPresent(forKey: .targetPrice)
        currentMinPrice = try c.decodeDecimalIfPresent(forKey: .currentMinPrice)
        belowTarget = try c.decodeIfPresent(Bool.self, forKey: .belowTarget) ?? false
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(barcode, forKey: .barcode)
        try c.encode(nameHe, forKey: .nameHe)
        try c.encodeDecimalOrNull(targetPrice, forKey: .targetPrice, scale: 2)
        try c.encodeDecimalOrNull(currentMinPrice, forKey: .currentMinPrice, scale: 2)
        try c.encode(belowTarget, forKey: .belowTarget)
    }
}

/// `PUT /v1/favorites/{barcode}` body; nil target is sent as JSON null.
struct FavoriteUpdate: Encodable, Hashable, Sendable {
    var targetPrice: Decimal?

    enum CodingKeys: String, CodingKey {
        case targetPrice = "target_price"
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encodeDecimalOrNull(targetPrice, forKey: .targetPrice, scale: 2)
    }
}

/// `GET /v1/lists` element. Also used for the POST/PATCH /lists responses, whose exact
/// shape is not fixed by the contract (`items_count` defaults to 0 when absent).
struct ShoppingListSummary: Codable, Hashable, Sendable, Identifiable {
    var id: String
    var name: String
    var itemsCount: Int

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case itemsCount = "items_count"
        case items
    }

    init(id: String, name: String, itemsCount: Int) {
        self.id = id
        self.name = name
        self.itemsCount = itemsCount
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeFlexibleID(forKey: .id)
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? ""
        if let count = try c.decodeIfPresent(Int.self, forKey: .itemsCount) {
            itemsCount = count
        } else if let items = try? c.decodeIfPresent([ShoppingListItem].self, forKey: .items) {
            itemsCount = items.count
        } else {
            itemsCount = 0
        }
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(id, forKey: .id)
        try c.encode(name, forKey: .name)
        try c.encode(itemsCount, forKey: .itemsCount)
    }
}

/// `GET /v1/lists/{id}` response.
struct ShoppingListDetail: Codable, Hashable, Sendable, Identifiable {
    var id: String
    var name: String
    var items: [ShoppingListItem]

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case items
    }

    var summary: ShoppingListSummary {
        ShoppingListSummary(id: id, name: name, itemsCount: items.count)
    }

    /// Basket input for this list's items.
    var basketItems: [BasketItemInput] {
        items.map { BasketItemInput(barcode: $0.barcode, qty: $0.qty) }
    }
}

extension ShoppingListDetail {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeFlexibleID(forKey: .id)
        name = try c.decodeIfPresent(String.self, forKey: .name) ?? ""
        items = try c.decodeIfPresent([ShoppingListItem].self, forKey: .items) ?? []
    }
}

/// One item of a shopping list.
struct ShoppingListItem: Codable, Hashable, Sendable, Identifiable {
    var barcode: String
    var nameHe: String
    var qty: Decimal

    var id: String { barcode }

    enum CodingKeys: String, CodingKey {
        case barcode
        case nameHe = "name_he"
        case qty
    }
}

extension ShoppingListItem {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        barcode = try c.decode(String.self, forKey: .barcode)
        nameHe = try c.decodeIfPresent(String.self, forKey: .nameHe) ?? ""
        qty = try c.decodeDecimalIfPresent(forKey: .qty) ?? 1
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(barcode, forKey: .barcode)
        try c.encode(nameHe, forKey: .nameHe)
        try c.encodeDecimal(qty, forKey: .qty)
    }
}

/// `POST /v1/lists` and `PATCH /v1/lists/{id}` body.
struct ListNameBody: Encodable, Sendable {
    var name: String
}

/// `PUT /v1/lists/{id}/items/{barcode}` body.
struct ListItemQtyBody: Encodable, Sendable {
    var qty: Decimal

    enum CodingKeys: String, CodingKey {
        case qty
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encodeDecimal(qty, forKey: .qty)
    }
}

/// `POST /v1/auth/device` body.
struct DeviceAuthBody: Encodable, Sendable {
    var deviceId: String

    enum CodingKeys: String, CodingKey {
        case deviceId = "device_id"
    }
}

extension KeyedDecodingContainer {
    /// Decodes an identifier that may be a JSON string (UUID) or a number.
    func decodeFlexibleID(forKey key: Key) throws -> String {
        if let text = try? decode(String.self, forKey: key) {
            return text
        }
        return String(try decode(Int.self, forKey: key))
    }
}

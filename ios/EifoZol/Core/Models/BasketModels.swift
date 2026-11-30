import Foundation

// Models for POST /v1/basket and POST /v1/lists/{id}/basket.

/// One requested basket item.
struct BasketItemInput: Codable, Hashable, Sendable {
    var barcode: String
    var qty: Decimal

    init(barcode: String, qty: Decimal = 1) {
        self.barcode = barcode
        self.qty = qty
    }

    enum CodingKeys: String, CodingKey {
        case barcode
        case qty
    }
}

extension BasketItemInput {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        barcode = try c.decode(String.self, forKey: .barcode)
        qty = try c.decodeDecimalIfPresent(forKey: .qty) ?? 1
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(barcode, forKey: .barcode)
        try c.encodeDecimal(qty, forKey: .qty)
    }
}

/// Basket response: stores sorted by `score` ascending (max 20).
struct BasketResponse: Codable, Hashable, Sendable {
    var stores: [BasketStore]
    var itemsCount: Int

    enum CodingKeys: String, CodingKey {
        case stores
        case itemsCount = "items_count"
    }

    var cheapest: BasketStore? { stores.first }
}

extension BasketResponse {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        stores = try c.decodeIfPresent([BasketStore].self, forKey: .stores) ?? []
        itemsCount = try c.decodeIfPresent(Int.self, forKey: .itemsCount) ?? 0
    }
}

/// One store's basket result. `score = total + penalty × missing.count`.
struct BasketStore: Codable, Hashable, Sendable, Identifiable {
    var store: Store
    var total: Decimal
    var availableCount: Int
    /// Barcodes the store does not sell.
    var missing: [String]
    var penalty: Decimal
    var score: Decimal
    var lines: [BasketLine]

    var id: Int { store.id }
    var isComplete: Bool { missing.isEmpty }

    enum CodingKeys: String, CodingKey {
        case store
        case total
        case availableCount = "available_count"
        case missing
        case penalty
        case score
        case lines
    }
}

extension BasketStore {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        store = try c.decode(Store.self, forKey: .store)
        total = try c.decodeDecimal(forKey: .total)
        availableCount = try c.decodeIfPresent(Int.self, forKey: .availableCount) ?? 0
        missing = try c.decodeIfPresent([String].self, forKey: .missing) ?? []
        penalty = try c.decodeDecimalIfPresent(forKey: .penalty) ?? 0
        score = try c.decodeDecimalIfPresent(forKey: .score) ?? total
        lines = try c.decodeIfPresent([BasketLine].self, forKey: .lines) ?? []
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(store, forKey: .store)
        try c.encodeDecimal(total, forKey: .total, scale: 2)
        try c.encode(availableCount, forKey: .availableCount)
        try c.encode(missing, forKey: .missing)
        try c.encodeDecimal(penalty, forKey: .penalty, scale: 2)
        try c.encodeDecimal(score, forKey: .score, scale: 2)
        try c.encode(lines, forKey: .lines)
    }
}

/// One priced line of a store's basket.
struct BasketLine: Codable, Hashable, Sendable, Identifiable {
    var barcode: String
    var nameHe: String
    var qty: Decimal
    var unitPrice: Decimal
    var lineTotal: Decimal
    var promoApplied: Promo?

    var id: String { barcode }

    enum CodingKeys: String, CodingKey {
        case barcode
        case nameHe = "name_he"
        case qty
        case unitPrice = "unit_price"
        case lineTotal = "line_total"
        case promoApplied = "promo_applied"
    }
}

extension BasketLine {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        barcode = try c.decode(String.self, forKey: .barcode)
        nameHe = try c.decodeIfPresent(String.self, forKey: .nameHe) ?? ""
        qty = try c.decodeDecimalIfPresent(forKey: .qty) ?? 1
        unitPrice = try c.decodeDecimal(forKey: .unitPrice)
        lineTotal = try c.decodeDecimal(forKey: .lineTotal)
        promoApplied = try c.decodeIfPresent(Promo.self, forKey: .promoApplied)
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(barcode, forKey: .barcode)
        try c.encode(nameHe, forKey: .nameHe)
        try c.encodeDecimal(qty, forKey: .qty)
        try c.encodeDecimal(unitPrice, forKey: .unitPrice, scale: 2)
        try c.encodeDecimal(lineTotal, forKey: .lineTotal, scale: 2)
        try c.encodeIfPresent(promoApplied, forKey: .promoApplied)
    }
}

/// Body for `/basket` (with items) and `/lists/{id}/basket` (items == nil → key omitted).
struct BasketRequestBody: Encodable, Sendable {
    var items: [BasketItemInput]?
    var location: LocationQuery
    var clubChains: [Int]

    enum CodingKeys: String, CodingKey {
        case items
        case clubChains = "club_chains"
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encodeIfPresent(items, forKey: .items)
        try c.encode(clubChains, forKey: .clubChains)
        try location.encodeBodyFields(to: encoder)
    }
}

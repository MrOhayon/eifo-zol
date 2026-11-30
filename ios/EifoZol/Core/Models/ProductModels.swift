import Foundation

// Models for /search, /products/{barcode} and /products/{barcode}/history.
// Prices arrive as strings ("12.50") and are decoded into Decimal.

/// `GET /v1/search` response.
struct SearchResponse: Codable, Hashable, Sendable {
    var total: Int
    var items: [SearchItem]

    enum CodingKeys: String, CodingKey {
        case total
        case items
    }
}

extension SearchResponse {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        items = try c.decodeIfPresent([SearchItem].self, forKey: .items) ?? []
        total = try c.decodeIfPresent(Int.self, forKey: .total) ?? items.count
    }
}

/// One search hit with price aggregates over the stores in the location filter.
struct SearchItem: Codable, Hashable, Sendable, Identifiable {
    var barcode: String
    var nameHe: String
    var manufacturer: String?
    /// 1 = global barcode, 0 = chain-internal code (`int:<chain_code>:<ItemCode>`).
    var itemType: Int
    var chainId: Int?
    var unitQty: Decimal?
    var unitType: String?
    /// nil when no store in range sells it.
    var minPrice: Decimal?
    var maxPrice: Decimal?
    var storeCount: Int

    var id: String { barcode }
    var isInternalCode: Bool { itemType == 0 || barcode.hasPrefix("int:") }

    enum CodingKeys: String, CodingKey {
        case barcode
        case nameHe = "name_he"
        case manufacturer
        case itemType = "item_type"
        case chainId = "chain_id"
        case unitQty = "unit_qty"
        case unitType = "unit_type"
        case minPrice = "min_price"
        case maxPrice = "max_price"
        case storeCount = "store_count"
    }
}

extension SearchItem {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        barcode = try c.decode(String.self, forKey: .barcode)
        nameHe = try c.decodeIfPresent(String.self, forKey: .nameHe) ?? ""
        manufacturer = try c.decodeIfPresent(String.self, forKey: .manufacturer)
        itemType = try c.decodeIfPresent(Int.self, forKey: .itemType) ?? 1
        chainId = try c.decodeIfPresent(Int.self, forKey: .chainId)
        unitQty = try c.decodeDecimalIfPresent(forKey: .unitQty)
        unitType = try c.decodeIfPresent(String.self, forKey: .unitType)
        minPrice = try c.decodeDecimalIfPresent(forKey: .minPrice)
        maxPrice = try c.decodeDecimalIfPresent(forKey: .maxPrice)
        storeCount = try c.decodeIfPresent(Int.self, forKey: .storeCount) ?? 0
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(barcode, forKey: .barcode)
        try c.encode(nameHe, forKey: .nameHe)
        try c.encodeIfPresent(manufacturer, forKey: .manufacturer)
        try c.encode(itemType, forKey: .itemType)
        try c.encodeIfPresent(chainId, forKey: .chainId)
        if let unitQty { try c.encodeDecimal(unitQty, forKey: .unitQty) }
        try c.encodeIfPresent(unitType, forKey: .unitType)
        if let minPrice { try c.encodeDecimal(minPrice, forKey: .minPrice, scale: 2) }
        if let maxPrice { try c.encodeDecimal(maxPrice, forKey: .maxPrice, scale: 2) }
        try c.encode(storeCount, forKey: .storeCount)
    }
}

/// `product` object inside ProductDetail.
struct Product: Codable, Hashable, Sendable, Identifiable {
    var barcode: String
    var nameHe: String
    var manufacturer: String?
    var itemType: Int
    var chainId: Int?
    var unitQty: Decimal?
    var unitType: String?
    var brand: String?
    var category: String?
    var isWeighted: Bool

    var id: String { barcode }
    var isInternalCode: Bool { itemType == 0 || barcode.hasPrefix("int:") }

    enum CodingKeys: String, CodingKey {
        case barcode
        case nameHe = "name_he"
        case manufacturer
        case itemType = "item_type"
        case chainId = "chain_id"
        case unitQty = "unit_qty"
        case unitType = "unit_type"
        case brand
        case category
        case isWeighted = "is_weighted"
    }
}

extension Product {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        barcode = try c.decode(String.self, forKey: .barcode)
        nameHe = try c.decodeIfPresent(String.self, forKey: .nameHe) ?? ""
        manufacturer = try c.decodeIfPresent(String.self, forKey: .manufacturer)
        itemType = try c.decodeIfPresent(Int.self, forKey: .itemType) ?? 1
        chainId = try c.decodeIfPresent(Int.self, forKey: .chainId)
        unitQty = try c.decodeDecimalIfPresent(forKey: .unitQty)
        unitType = try c.decodeIfPresent(String.self, forKey: .unitType)
        brand = try c.decodeIfPresent(String.self, forKey: .brand)
        category = try c.decodeIfPresent(String.self, forKey: .category)
        isWeighted = try c.decodeIfPresent(Bool.self, forKey: .isWeighted) ?? false
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(barcode, forKey: .barcode)
        try c.encode(nameHe, forKey: .nameHe)
        try c.encodeIfPresent(manufacturer, forKey: .manufacturer)
        try c.encode(itemType, forKey: .itemType)
        try c.encodeIfPresent(chainId, forKey: .chainId)
        if let unitQty { try c.encodeDecimal(unitQty, forKey: .unitQty) }
        try c.encodeIfPresent(unitType, forKey: .unitType)
        try c.encodeIfPresent(brand, forKey: .brand)
        try c.encodeIfPresent(category, forKey: .category)
        try c.encode(isWeighted, forKey: .isWeighted)
    }
}

/// A promotion; `discountedPrice` is always normalised by the server to a per-unit price.
struct Promo: Codable, Hashable, Sendable, Identifiable {
    var id: Int
    var description: String
    var minQty: Decimal
    var discountedPrice: Decimal?
    var clubOnly: Bool
    var startsAt: Date?
    var endsAt: Date?

    enum CodingKeys: String, CodingKey {
        case id
        case description
        case minQty = "min_qty"
        case discountedPrice = "discounted_price"
        case clubOnly = "club_only"
        case startsAt = "starts_at"
        case endsAt = "ends_at"
    }
}

extension Promo {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(Int.self, forKey: .id)
        description = try c.decodeIfPresent(String.self, forKey: .description) ?? ""
        minQty = try c.decodeDecimalIfPresent(forKey: .minQty) ?? 1
        discountedPrice = try c.decodeDecimalIfPresent(forKey: .discountedPrice)
        clubOnly = try c.decodeIfPresent(Bool.self, forKey: .clubOnly) ?? false
        startsAt = try c.decodeIfPresent(Date.self, forKey: .startsAt)
        endsAt = try c.decodeIfPresent(Date.self, forKey: .endsAt)
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(id, forKey: .id)
        try c.encode(description, forKey: .description)
        try c.encodeDecimal(minQty, forKey: .minQty)
        if let discountedPrice { try c.encodeDecimal(discountedPrice, forKey: .discountedPrice, scale: 2) }
        try c.encode(clubOnly, forKey: .clubOnly)
        try c.encodeIfPresent(startsAt, forKey: .startsAt)
        try c.encodeIfPresent(endsAt, forKey: .endsAt)
    }
}

/// Price of one product in one store (`ProductDetail.prices[]`).
struct StorePrice: Codable, Hashable, Sendable, Identifiable {
    var store: Store
    var price: Decimal
    /// Per kg / liter, computed by the server from the list price `price`; nil when the
    /// unit cannot be normalised.
    var unitPrice: Decimal?
    /// Unit of `unitPrice` for this store's row ("kg" / "l"), when the API sends it.
    /// The product's `unit_type` comes from one chain and can differ from this store's unit.
    var unitPriceUnit: String?
    var observedAt: Date?
    var promotions: [Promo]
    var bestPublicPrice: Decimal
    var bestClubPrice: Decimal?

    var id: Int { store.id }

    /// True when a club-only promotion beats the best public price.
    var hasClubDeal: Bool {
        guard let bestClubPrice else { return false }
        return bestClubPrice < bestPublicPrice
    }

    enum CodingKeys: String, CodingKey {
        case store
        case price
        case unitPrice = "unit_price"
        case unitPriceUnit = "unit_price_unit"
        case observedAt = "observed_at"
        case promotions
        case bestPublicPrice = "best_public_price"
        case bestClubPrice = "best_club_price"
    }
}

extension StorePrice {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        store = try c.decode(Store.self, forKey: .store)
        price = try c.decodeDecimal(forKey: .price)
        unitPrice = try c.decodeDecimalIfPresent(forKey: .unitPrice)
        unitPriceUnit = try c.decodeIfPresent(String.self, forKey: .unitPriceUnit)
        observedAt = try c.decodeIfPresent(Date.self, forKey: .observedAt)
        promotions = try c.decodeIfPresent([Promo].self, forKey: .promotions) ?? []
        bestPublicPrice = try c.decodeDecimalIfPresent(forKey: .bestPublicPrice) ?? price
        bestClubPrice = try c.decodeDecimalIfPresent(forKey: .bestClubPrice)
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(store, forKey: .store)
        try c.encodeDecimal(price, forKey: .price, scale: 2)
        if let unitPrice { try c.encodeDecimal(unitPrice, forKey: .unitPrice, scale: 4) }
        try c.encodeIfPresent(unitPriceUnit, forKey: .unitPriceUnit)
        try c.encodeIfPresent(observedAt, forKey: .observedAt)
        try c.encode(promotions, forKey: .promotions)
        try c.encodeDecimal(bestPublicPrice, forKey: .bestPublicPrice, scale: 2)
        if let bestClubPrice { try c.encodeDecimal(bestClubPrice, forKey: .bestClubPrice, scale: 2) }
    }
}

extension StorePrice {
    /// The public (non-club) promotion behind `bestPublicPrice`; nil when the list price is
    /// the best public price. The server computes both from the same per-unit rounding, so
    /// the prices match exactly. The smallest minimum quantity wins a tie.
    var bestPublicPromo: Promo? {
        guard bestPublicPrice < price else { return nil }
        return promotions
            .filter { !$0.clubOnly && $0.discountedPrice == bestPublicPrice }
            .min { $0.minQty < $1.minQty }
    }

    /// How many units must be bought to pay `bestPublicPrice` per unit ("2ב38" -> 2);
    /// nil when a single unit already gets it.
    var bestPublicMinQty: Decimal? {
        guard let promo = bestPublicPromo, promo.minQty > 1 else { return nil }
        return promo.minQty
    }

    /// What one unit costs without a club card: the list price, or a public promotion that
    /// needs no more than one unit.
    var singleUnitPrice: Decimal {
        let singles = promotions.compactMap { promo -> Decimal? in
            guard !promo.clubOnly, promo.minQty <= 1, let discounted = promo.discountedPrice else { return nil }
            return discounted
        }
        guard let cheapest = singles.min(), cheapest < price else { return price }
        return cheapest
    }

    /// `unitPrice` (from the list price) rescaled to `shownPrice`, so the per-kg / per-liter
    /// figure under a promotion price matches it. nil without a unit price.
    func unitPrice(matching shownPrice: Decimal) -> Decimal? {
        guard let unitPrice, price > 0 else { return nil }
        if shownPrice == price { return unitPrice }
        var scaled = unitPrice * shownPrice / price
        var rounded = Decimal()
        NSDecimalRound(&rounded, &scaled, 4, .plain)
        return rounded
    }

    /// Unit that `unitPrice` is per: this row's `unit_price_unit` when the API sends it,
    /// else the product's `unit_type` when that is a weight or a volume; nil otherwise
    /// (the unit price is then not shown).
    func priceUnit(productUnitType: String?) -> PriceUnit? {
        PriceUnit(apiValue: unitPriceUnit) ?? PriceUnit(unitType: productUnitType)
    }
}

/// Lowest price seen in the last 12 months.
struct YearlyMin: Codable, Hashable, Sendable {
    var price: Decimal
    var chainName: String?
    var storeName: String?
    var observedAt: Date?

    enum CodingKeys: String, CodingKey {
        case price
        case chainName = "chain_name"
        case storeName = "store_name"
        case observedAt = "observed_at"
    }
}

extension YearlyMin {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        price = try c.decodeDecimal(forKey: .price)
        chainName = try c.decodeIfPresent(String.self, forKey: .chainName)
        storeName = try c.decodeIfPresent(String.self, forKey: .storeName)
        observedAt = try c.decodeIfPresent(Date.self, forKey: .observedAt)
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encodeDecimal(price, forKey: .price, scale: 2)
        try c.encodeIfPresent(chainName, forKey: .chainName)
        try c.encodeIfPresent(storeName, forKey: .storeName)
        try c.encodeIfPresent(observedAt, forKey: .observedAt)
    }
}

/// `GET /v1/products/{barcode}` response.
struct ProductDetail: Codable, Hashable, Sendable {
    var product: Product
    /// Sorted by `bestPublicPrice` ascending (server order is kept).
    var prices: [StorePrice]
    var yearlyMin: YearlyMin?

    enum CodingKeys: String, CodingKey {
        case product
        case prices
        case yearlyMin = "yearly_min"
    }

    var storePrices: [StorePrice] { prices.filter { $0.store.channel == .store } }
    var onlinePrices: [StorePrice] { prices.filter { $0.store.channel == .online } }
    var hasBothChannels: Bool { !storePrices.isEmpty && !onlinePrices.isEmpty }
}

extension ProductDetail {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        product = try c.decode(Product.self, forKey: .product)
        prices = try c.decodeIfPresent([StorePrice].self, forKey: .prices) ?? []
        yearlyMin = try c.decodeIfPresent(YearlyMin.self, forKey: .yearlyMin)
    }
}

/// `GET /v1/products/{barcode}/history` response.
struct PriceHistory: Codable, Hashable, Sendable {
    var barcode: String
    var series: [PriceHistorySeries]
    var yearlyMin: YearlyMin?

    enum CodingKeys: String, CodingKey {
        case barcode
        case series
        case yearlyMin = "yearly_min"
    }
}

extension PriceHistory {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        barcode = try c.decode(String.self, forKey: .barcode)
        series = try c.decodeIfPresent([PriceHistorySeries].self, forKey: .series) ?? []
        yearlyMin = try c.decodeIfPresent(YearlyMin.self, forKey: .yearlyMin)
    }
}

/// Daily minimum price of one chain.
struct PriceHistorySeries: Codable, Hashable, Sendable, Identifiable {
    var chainId: Int
    var chainName: String
    var points: [PriceHistoryPoint]

    var id: Int { chainId }

    enum CodingKeys: String, CodingKey {
        case chainId = "chain_id"
        case chainName = "chain_name"
        case points
    }
}

extension PriceHistorySeries {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        chainId = try c.decode(Int.self, forKey: .chainId)
        chainName = try c.decodeIfPresent(String.self, forKey: .chainName) ?? ""
        points = try c.decodeIfPresent([PriceHistoryPoint].self, forKey: .points) ?? []
    }
}

/// One day of a history series. `day` is the raw "YYYY-MM-DD"; `date` is midnight UTC of that day.
struct PriceHistoryPoint: Codable, Hashable, Sendable, Identifiable {
    var day: String
    var date: Date
    var minPrice: Decimal

    var id: String { day }

    enum CodingKeys: String, CodingKey {
        case day = "date"
        case minPrice = "min_price"
    }
}

extension PriceHistoryPoint {
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        day = try c.decode(String.self, forKey: .day)
        guard let parsed = ISODate.parse(day) else {
            throw DecodingError.dataCorruptedError(
                forKey: .day, in: c, debugDescription: "Unrecognised history date \"\(day)\""
            )
        }
        date = parsed
        minPrice = try c.decodeDecimal(forKey: .minPrice)
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(day, forKey: .day)
        try c.encodeDecimal(minPrice, forKey: .minPrice, scale: 2)
    }
}

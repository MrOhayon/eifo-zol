import Foundation
import Observation
import SwiftData

/// Everything that changes a basket result: when it changes, the results reload.
struct BasketFilterKey: Hashable, Sendable {
    var serverURL: String
    var locationMode: LocationMode
    var cityName: String?
    var radiusKm: Double
    var channels: [StoreChannel]
    var clubChains: [Int]
}

/// Loads `POST /v1/lists/{id}/basket`, keeps the last result in the SwiftData cache and
/// falls back to it when the server cannot be reached.
@MainActor
@Observable
final class BasketResultsModel {
    let listID: String

    private(set) var response: BasketResponse?
    /// When `response` was computed (now for a fresh result, the cache date otherwise).
    private(set) var savedAt: Date?
    /// True while `response` comes from the cache rather than this session's request.
    private(set) var isShowingCache = false
    private(set) var isLoading = false
    /// Last load failure. With a cached `response` it is shown as a banner, otherwise full screen.
    private(set) var loadError: APIError?
    /// Location filter of the last request (nil before the first one).
    private(set) var usedLocation: LocationQuery?

    @ObservationIgnored private var loadedKey: BasketFilterKey?
    @ObservationIgnored private var generation = 0

    init(listID: String) {
        self.listID = listID
    }

    var cacheKey: String { CacheStore.basketKey(listID: listID) }

    /// True when `load` would hit the server for this key.
    func needsLoad(for key: BasketFilterKey) -> Bool {
        response == nil || isShowingCache || loadedKey != key || loadError != nil
    }

    /// Shows the cached basket (if any) before the first request finishes.
    func showCacheIfEmpty(in context: ModelContext) {
        guard response == nil, let cached = CacheStore.basket(key: cacheKey, in: context) else { return }
        response = cached.response
        savedAt = cached.savedAt
        isShowingCache = true
    }

    func load(
        api: APIClient,
        query: LocationQuery,
        clubChains: [Int],
        key: BasketFilterKey,
        context: ModelContext
    ) async {
        generation += 1
        let current = generation
        showCacheIfEmpty(in: context)
        isLoading = true
        usedLocation = query
        do {
            let fresh = try await api.listBasket(listID: listID, location: query, clubChains: clubChains)
            guard current == generation else { return }
            response = fresh
            savedAt = Date()
            isShowingCache = false
            loadError = nil
            loadedKey = key
            isLoading = false
            CacheStore.saveBasket(fresh, key: cacheKey, in: context)
        } catch {
            guard current == generation else { return }
            isLoading = false
            let apiError = APIError.wrap(error)
            guard !apiError.isCancelled else { return }
            loadError = apiError
        }
    }
}

/// Derived facts for the basket screen. Pure functions over the API response.
enum BasketInsights {
    /// Total ranking penalty of a store: `score - total` (= penalty × missing count per contract),
    /// falling back to `penalty × missing.count` when the server sends no usable score.
    static func penaltyTotal(of store: BasketStore) -> Decimal {
        guard !store.missing.isEmpty else { return 0 }
        let fromScore = store.score - store.total
        if fromScore > 0 { return fromScore }
        return store.penalty * Decimal(store.missing.count)
    }

    /// Penalty per missing item (`penalty` in the contract).
    static func penaltyPerItem(of store: BasketStore) -> Decimal {
        guard !store.missing.isEmpty else { return store.penalty }
        if store.penalty > 0 { return store.penalty }
        return penaltyTotal(of: store) / Decimal(store.missing.count)
    }

    /// The per-item penalty to explain on screen (first store with missing items).
    static func penaltyPerItem(in response: BasketResponse) -> Decimal? {
        guard let store = response.stores.first(where: { !$0.missing.isEmpty }) else { return nil }
        return penaltyPerItem(of: store)
    }

    static func hasMissingItems(_ response: BasketResponse) -> Bool {
        response.stores.contains { !$0.missing.isEmpty }
    }

    /// Money saved thanks to promotions in one store: Σ (unit price × qty − line total).
    static func promoSavings(of store: BasketStore) -> Decimal {
        store.lines.reduce(Decimal(0)) { sum, line in
            let regular = line.unitPrice * line.qty
            let saved = regular - line.lineTotal
            return saved > 0 ? sum + saved : sum
        }
    }

    /// Regular price of a line (unit price × qty), shown struck through when a promo lowered it.
    static func regularTotal(of line: BasketLine) -> Decimal {
        line.unitPrice * line.qty
    }

    struct Savings: Hashable {
        /// How much cheaper the best store is.
        var amount: Decimal
        /// The store it is compared with.
        var comparedWith: BasketStore
        /// True when stores with the same items exist and totals are compared; false when
        /// only ranking scores (total + missing-item penalty) could be compared.
        var isSameItems: Bool
        /// Stores in the comparison, the best one included.
        var comparedCount: Int
    }

    /// Savings of the cheapest store vs the most expensive one shown.
    /// Compares totals among stores that miss exactly the same items as the best one;
    /// otherwise compares ranking scores so a partial basket never looks like a saving.
    static func savings(in response: BasketResponse) -> Savings? {
        guard let best = response.stores.first, response.stores.count > 1 else { return nil }
        let bestMissing = Set(best.missing)
        let comparable = response.stores.dropFirst().filter { Set($0.missing) == bestMissing }
        if let priciest = comparable.max(by: { $0.total < $1.total }), priciest.total > best.total {
            return Savings(
                amount: priciest.total - best.total,
                comparedWith: priciest,
                isSameItems: true,
                comparedCount: comparable.count + 1
            )
        }
        if let worst = response.stores.dropFirst().max(by: { $0.score < $1.score }), worst.score > best.score {
            return Savings(
                amount: worst.score - best.score,
                comparedWith: worst,
                isSameItems: false,
                comparedCount: response.stores.count
            )
        }
        return nil
    }

    /// Hebrew names by barcode: from the list first, then from any store's lines.
    static func names(listItems: [ShoppingListItem], response: BasketResponse?) -> [String: String] {
        var names: [String: String] = [:]
        for store in response?.stores ?? [] {
            for line in store.lines where !line.nameHe.isEmpty && names[line.barcode] == nil {
                names[line.barcode] = line.nameHe
            }
        }
        for item in listItems where !item.nameHe.isEmpty {
            names[item.barcode] = item.nameHe
        }
        return names
    }

    /// Display name of a barcode (falls back to the code itself).
    static func name(of barcode: String, in names: [String: String]) -> String {
        if let name = names[barcode], !name.isEmpty { return name }
        return ListsBarcodeText.display(barcode)
    }
}

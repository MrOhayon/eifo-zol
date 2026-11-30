import Foundation
import SwiftData

// Offline cache (contracts §6): recent searches, favorites and the last basket per list.
// The server stays the source of truth; these rows are only for display when offline.

/// A search the user ran (most recent first, capped at `CacheStore.recentSearchLimit`).
@Model
final class RecentSearch {
    @Attribute(.unique) var query: String
    var searchedAt: Date

    init(query: String, searchedAt: Date = Date()) {
        self.query = query
        self.searchedAt = searchedAt
    }
}

/// Last known state of one favorite. Prices are stored as decimal strings to keep them exact.
@Model
final class CachedFavorite {
    @Attribute(.unique) var barcode: String
    var nameHe: String
    var targetPriceText: String?
    var currentMinPriceText: String?
    var belowTarget: Bool
    var updatedAt: Date

    init(favorite: Favorite, updatedAt: Date = Date()) {
        barcode = favorite.barcode
        nameHe = favorite.nameHe
        targetPriceText = favorite.targetPrice.map { DecimalCoding.string($0, scale: 2) }
        currentMinPriceText = favorite.currentMinPrice.map { DecimalCoding.string($0, scale: 2) }
        belowTarget = favorite.belowTarget
        self.updatedAt = updatedAt
    }

    func update(from favorite: Favorite, at date: Date = Date()) {
        nameHe = favorite.nameHe
        targetPriceText = favorite.targetPrice.map { DecimalCoding.string($0, scale: 2) }
        currentMinPriceText = favorite.currentMinPrice.map { DecimalCoding.string($0, scale: 2) }
        belowTarget = favorite.belowTarget
        updatedAt = date
    }

    var targetPrice: Decimal? { targetPriceText.flatMap(DecimalCoding.parse) }
    var currentMinPrice: Decimal? { currentMinPriceText.flatMap(DecimalCoding.parse) }

    /// Back to the API model for shared UI code.
    var favorite: Favorite {
        Favorite(
            barcode: barcode,
            nameHe: nameHe,
            targetPrice: targetPrice,
            currentMinPrice: currentMinPrice,
            belowTarget: belowTarget
        )
    }
}

/// The last basket result for a key ("list:<id>" or `CacheStore.adHocBasketKey`), stored as JSON.
@Model
final class CachedBasket {
    @Attribute(.unique) var key: String
    var payload: Data
    var savedAt: Date

    init(key: String, payload: Data, savedAt: Date = Date()) {
        self.key = key
        self.payload = payload
        self.savedAt = savedAt
    }

    var response: BasketResponse? {
        try? JSONDecoder.eifoZol().decode(BasketResponse.self, from: payload)
    }
}

/// Container factory and small helpers around the cache models (call on the main actor
/// with the view's `@Environment(\.modelContext)`).
@MainActor
enum CacheStore {
    static let recentSearchLimit = 20
    static let adHocBasketKey = "basket:adhoc"

    static var schema: Schema {
        Schema([RecentSearch.self, CachedFavorite.self, CachedBasket.self])
    }

    /// Creates the on-disk container. If the store cannot be opened (e.g. an incompatible
    /// schema from an older build) it is deleted and recreated; as a last resort the cache
    /// lives in memory so the app still launches.
    static func makeContainer() -> ModelContainer {
        let url = storeURL()
        if let container = try? ModelContainer(for: schema, configurations: [ModelConfiguration(schema: schema, url: url)]) {
            return container
        }
        removeStoreFiles(at: url)
        if let container = try? ModelContainer(for: schema, configurations: [ModelConfiguration(schema: schema, url: url)]) {
            return container
        }
        do {
            return try ModelContainer(for: schema, configurations: [ModelConfiguration(schema: schema, isStoredInMemoryOnly: true)])
        } catch {
            fatalError("Cannot create even an in-memory SwiftData container: \(error)")
        }
    }

    /// In-memory container for SwiftUI previews.
    static func makePreviewContainer() -> ModelContainer {
        do {
            return try ModelContainer(for: schema, configurations: [ModelConfiguration(schema: schema, isStoredInMemoryOnly: true)])
        } catch {
            fatalError("Cannot create preview container: \(error)")
        }
    }

    private static func storeURL() -> URL {
        let fileManager = FileManager.default
        let base = (try? fileManager.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? fileManager.temporaryDirectory
        let directory = base.appendingPathComponent("Cache", isDirectory: true)
        try? fileManager.createDirectory(at: directory, withIntermediateDirectories: true)
        return directory.appendingPathComponent("EifoZolCache.store")
    }

    private static func removeStoreFiles(at url: URL) {
        let fileManager = FileManager.default
        for suffix in ["", "-shm", "-wal"] {
            let file = URL(fileURLWithPath: url.path + suffix)
            try? fileManager.removeItem(at: file)
        }
    }

    // MARK: Recent searches

    /// Records a search (moves an existing one to the top) and trims the list.
    static func recordSearch(_ rawQuery: String, in context: ModelContext) {
        let query = rawQuery.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !query.isEmpty else { return }
        let descriptor = FetchDescriptor<RecentSearch>(predicate: #Predicate<RecentSearch> { $0.query == query })
        if let existing = try? context.fetch(descriptor).first {
            existing.searchedAt = Date()
        } else {
            context.insert(RecentSearch(query: query))
        }
        trimRecentSearches(in: context)
        try? context.save()
    }

    static func recentSearches(in context: ModelContext) -> [RecentSearch] {
        var descriptor = FetchDescriptor<RecentSearch>(sortBy: [SortDescriptor(\.searchedAt, order: .reverse)])
        descriptor.fetchLimit = recentSearchLimit
        return (try? context.fetch(descriptor)) ?? []
    }

    static func clearRecentSearches(in context: ModelContext) {
        try? context.delete(model: RecentSearch.self)
        try? context.save()
    }

    private static func trimRecentSearches(in context: ModelContext) {
        let descriptor = FetchDescriptor<RecentSearch>(sortBy: [SortDescriptor(\.searchedAt, order: .reverse)])
        guard let all = try? context.fetch(descriptor), all.count > recentSearchLimit else { return }
        for item in all.dropFirst(recentSearchLimit) {
            context.delete(item)
        }
    }

    // MARK: Favorites

    /// Replaces the cached favorites with the server's list.
    static func replaceFavorites(with favorites: [Favorite], in context: ModelContext) {
        let existing = (try? context.fetch(FetchDescriptor<CachedFavorite>())) ?? []
        var byBarcode: [String: CachedFavorite] = [:]
        for item in existing { byBarcode[item.barcode] = item }
        let now = Date()
        let incoming = Set(favorites.map(\.barcode))
        for favorite in favorites {
            if let cached = byBarcode[favorite.barcode] {
                cached.update(from: favorite, at: now)
            } else {
                context.insert(CachedFavorite(favorite: favorite, updatedAt: now))
            }
        }
        for item in existing where !incoming.contains(item.barcode) {
            context.delete(item)
        }
        try? context.save()
    }

    static func cachedFavorites(in context: ModelContext) -> [Favorite] {
        let descriptor = FetchDescriptor<CachedFavorite>(sortBy: [SortDescriptor(\.nameHe)])
        return ((try? context.fetch(descriptor)) ?? []).map(\.favorite)
    }

    // MARK: Baskets

    static func basketKey(listID: String) -> String { "list:" + listID }

    static func saveBasket(_ response: BasketResponse, key: String, in context: ModelContext) {
        guard let payload = try? JSONEncoder.eifoZol().encode(response) else { return }
        let descriptor = FetchDescriptor<CachedBasket>(predicate: #Predicate<CachedBasket> { $0.key == key })
        if let existing = try? context.fetch(descriptor).first {
            existing.payload = payload
            existing.savedAt = Date()
        } else {
            context.insert(CachedBasket(key: key, payload: payload))
        }
        try? context.save()
    }

    /// The cached basket and when it was saved.
    static func basket(key: String, in context: ModelContext) -> (response: BasketResponse, savedAt: Date)? {
        let descriptor = FetchDescriptor<CachedBasket>(predicate: #Predicate<CachedBasket> { $0.key == key })
        guard let cached = try? context.fetch(descriptor).first, let response = cached.response else { return nil }
        return (response, cached.savedAt)
    }
}

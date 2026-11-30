import Foundation
import Observation
import SwiftData

/// State of the favorites tab: the server list, with the SwiftData cache as offline fallback.
///
/// Every successful `GET /v1/favorites` is mirrored into the cache with
/// `CacheStore.replaceFavorites(with:in:)`, because the tab badge in RootView counts cached
/// favorites whose `belowTarget` is true.
@MainActor
@Observable
final class FavoritesModel {
    /// Favorites in display order: below target first, then by name.
    private(set) var favorites: [Favorite] = []
    /// True while a request to `GET /v1/favorites` is running.
    private(set) var isLoading = false
    /// True after the first load finished (successfully or not).
    private(set) var hasLoadedOnce = false
    /// The last load failure; nil after a successful load.
    private(set) var loadError: APIError?
    /// Set when the shown list comes from the offline cache: the oldest cache timestamp.
    private(set) var cachedAt: Date?
    /// Hebrew message for a failed delete, shown in an alert.
    var actionError: String?

    @ObservationIgnored private var loadTask: Task<Void, Never>?
    /// Location filter sent with `GET /v1/favorites`; nil = the server uses the saved profile.
    @ObservationIgnored var location: LocationQuery?

    /// Number of favorites whose current minimum price is at or below the target.
    var belowTargetCount: Int {
        favorites.filter(\.belowTarget).count
    }

    /// Loads the favorites from the server. Concurrent calls share one request.
    /// On a failure the cached list (if any) stays on screen.
    func load(api: APIClient, context: ModelContext) async {
        if let running = loadTask {
            await running.value
            return
        }
        if !hasLoadedOnce, favorites.isEmpty {
            showCache(in: context)
        }
        let task = Task<Void, Never> { [weak self] in
            guard let self else { return }
            await self.performLoad(api: api, context: context)
        }
        loadTask = task
        await task.value
        loadTask = nil
    }

    private func performLoad(api: APIClient, context: ModelContext) async {
        isLoading = true
        defer { isLoading = false }
        do {
            let fresh = try await api.favorites(location: location)
            favorites = Self.sorted(fresh)
            cachedAt = nil
            loadError = nil
            hasLoadedOnce = true
            CacheStore.replaceFavorites(with: fresh, in: context)
        } catch {
            let apiError = APIError.wrap(error)
            hasLoadedOnce = true
            if apiError.isCancelled {
                return
            }
            loadError = apiError
            if favorites.isEmpty || cachedAt != nil {
                showCache(in: context)
            }
        }
    }

    /// Removes a favorite (optimistically) and mirrors the change into the cache.
    func remove(_ favorite: Favorite, api: APIClient, context: ModelContext) async {
        guard let index = favorites.firstIndex(where: { $0.barcode == favorite.barcode }) else { return }
        favorites.remove(at: index)
        do {
            try await api.removeFavorite(barcode: favorite.barcode)
        } catch {
            let apiError = APIError.wrap(error)
            if !apiError.isNotFound {
                // 404 means it is already gone on the server; anything else restores the row.
                favorites.insert(favorite, at: min(index, favorites.count))
                if !apiError.isCancelled {
                    actionError = "לא הצלחנו להסיר את המוצר מהמועדפים. " + apiError.userMessage
                }
                return
            }
        }
        CacheStore.replaceFavorites(with: favorites, in: context)
        await load(api: api, context: context)
    }

    /// Sets or clears (`nil`) the target price. Throws `APIError` so the editor can show it.
    func setTarget(_ target: Decimal?, for barcode: String, api: APIClient, context: ModelContext) async throws {
        do {
            try await api.setFavorite(barcode: barcode, targetPrice: target)
        } catch {
            throw APIError.wrap(error)
        }
        if let index = favorites.firstIndex(where: { $0.barcode == barcode }) {
            var updated = favorites[index]
            updated.targetPrice = target
            if let target, let current = updated.currentMinPrice {
                updated.belowTarget = current <= target
            } else {
                updated.belowTarget = false
            }
            favorites[index] = updated
            favorites = Self.sorted(favorites)
        }
        CacheStore.replaceFavorites(with: favorites, in: context)
        // The server computes `below_target`; refresh to show its answer.
        await load(api: api, context: context)
    }

    private func showCache(in context: ModelContext) {
        let descriptor = FetchDescriptor<CachedFavorite>(sortBy: [SortDescriptor(\CachedFavorite.nameHe)])
        let rows = (try? context.fetch(descriptor)) ?? []
        guard !rows.isEmpty else { return }
        favorites = Self.sorted(rows.map { $0.favorite })
        cachedAt = rows.map { $0.updatedAt }.min()
    }

    static func sorted(_ items: [Favorite]) -> [Favorite] {
        items.sorted { lhs, rhs in
            if lhs.belowTarget != rhs.belowTarget {
                return lhs.belowTarget
            }
            let lhsName = lhs.nameHe.isEmpty ? lhs.barcode : lhs.nameHe
            let rhsName = rhs.nameHe.isEmpty ? rhs.barcode : rhs.nameHe
            return lhsName.localizedStandardCompare(rhsName) == .orderedAscending
        }
    }
}

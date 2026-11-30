import Foundation
import Observation
import SwiftData

/// What a product screen was loaded for: the barcode plus every setting that changes
/// the prices the server returns. Used as the `.task(id:)` of the product screen.
struct ProductLoadKey: Hashable, Sendable {
    var barcode: String
    var locationMode: LocationMode
    var cityName: String?
    var radiusKm: Double
    var channels: [StoreChannel]
    var clubChains: [Int]
}

/// State of the product screen: prices, 12-month history, favorite and list actions.
@MainActor
@Observable
final class ProductDetailModel {
    enum Phase {
        case loading
        case loaded(ProductDetail)
        case notFound
        case failed(Error)
    }

    enum HistoryState {
        case idle
        case loading
        case loaded(PriceHistory)
        case failed
    }

    enum ListsState: Equatable {
        case idle
        case loading
        case loaded
        case failed
    }

    /// Short confirmation shown at the bottom of the screen.
    struct Banner: Identifiable, Equatable {
        enum Action: Equatable {
            case openLists
            case setTarget
        }

        let id = UUID()
        let message: String
        let action: Action?
    }

    static let historyDays = 365

    private(set) var phase: Phase = .loading
    private(set) var history: HistoryState = .idle

    private(set) var isFavorite = false
    private(set) var targetPrice: Decimal?
    private(set) var belowTarget = false
    private(set) var isUpdatingFavorite = false

    private(set) var lists: [ShoppingListSummary] = []
    private(set) var listsState: ListsState = .idle
    private(set) var isAddingToList = false

    private(set) var banner: Banner?
    /// Hebrew error text for an alert; the view clears it when the alert is dismissed.
    var alertMessage: String?

    @ObservationIgnored private var loadedKey: ProductLoadKey?
    @ObservationIgnored private var historyBarcode: String?
    /// Location filter of the last product load; favorites are re-read with it so the
    /// cached `belowTarget` (tab badge) matches the Favorites tab.
    @ObservationIgnored private var lastLocation: LocationQuery?

    var detail: ProductDetail? {
        if case .loaded(let detail) = phase { return detail }
        return nil
    }

    private var isHistoryLoaded: Bool {
        if case .loaded = history { return true }
        return false
    }

    // MARK: - Loading

    /// Loads prices (always, unless `key` is already on screen) and the history (once per barcode,
    /// or again when `force`). A failed history only hides the chart.
    func load(key: ProductLoadKey, location: LocationQuery, api: APIClient, force: Bool) async {
        if !force, loadedKey == key, detail != nil { return }
        lastLocation = location
        let barcode = key.barcode
        let needsHistory = force || historyBarcode != barcode || !isHistoryLoaded
        if detail == nil || loadedKey?.barcode != barcode {
            phase = .loading
        }
        if needsHistory, !isHistoryLoaded || historyBarcode != barcode {
            history = .loading
        }

        async let historyOutcome = Self.fetchHistory(api: api, barcode: barcode, enabled: needsHistory)

        var productError: Error?
        do {
            let loaded = try await api.product(barcode: barcode, location: location, clubChains: key.clubChains)
            phase = .loaded(loaded)
            loadedKey = key
        } catch {
            productError = error
        }

        if let outcome = await historyOutcome {
            switch outcome {
            case .success(let loadedHistory):
                history = .loaded(loadedHistory)
                historyBarcode = barcode
            case .failure(let error):
                if Self.isCancellation(error) {
                    if !isHistoryLoaded { history = .idle }
                } else if !isHistoryLoaded || historyBarcode != barcode {
                    history = .failed
                }
            }
        }

        guard let productError else { return }
        if Self.isCancellation(productError) {
            // The screen went away mid-request; the next appearance loads again.
            loadedKey = nil
            return
        }
        let apiError = APIError.wrap(productError)
        if apiError.isNotFound {
            phase = .notFound
            loadedKey = nil
        } else if detail != nil, loadedKey?.barcode == barcode {
            // A refresh failed: keep the prices on screen and say so.
            alertMessage = "לא הצלחנו לרענן את המחירים. " + apiError.userMessage
        } else {
            phase = .failed(apiError)
            loadedKey = nil
        }
    }

    /// Retries only the 12-month history.
    func reloadHistory(barcode: String, api: APIClient) async {
        history = .loading
        if let outcome = await Self.fetchHistory(api: api, barcode: barcode, enabled: true) {
            switch outcome {
            case .success(let loadedHistory):
                history = .loaded(loadedHistory)
                historyBarcode = barcode
            case .failure(let error):
                history = Self.isCancellation(error) ? .idle : .failed
            }
        }
    }

    private static func fetchHistory(api: APIClient, barcode: String, enabled: Bool) async -> Result<PriceHistory, Error>? {
        guard enabled else { return nil }
        do {
            return .success(try await api.productHistory(barcode: barcode, days: historyDays))
        } catch {
            return .failure(error)
        }
    }

    // MARK: - Favorites

    /// Shows the cached favorite state at once. The server refresh (`refreshFavorites`) runs
    /// after the product load, when the location filter is known.
    func showCachedFavorite(barcode: String, context: ModelContext) {
        applyFavorite(CacheStore.cachedFavorites(in: context).first(where: { $0.barcode == barcode }))
    }

    /// Adds the product to favorites or changes its target (`nil` = no target).
    @discardableResult
    func saveFavorite(barcode: String, target: Decimal?, api: APIClient, context: ModelContext) async -> Bool {
        guard !isUpdatingFavorite else { return false }
        isUpdatingFavorite = true
        defer { isUpdatingFavorite = false }
        let wasFavorite = isFavorite
        do {
            try await api.setFavorite(barcode: barcode, targetPrice: target)
        } catch {
            if !Self.isCancellation(error) {
                alertMessage = "לא הצלחנו לשמור את המוצר במועדפים. " + error.userMessage
            }
            return false
        }
        isFavorite = true
        targetPrice = target
        await refreshFavorites(barcode: barcode, api: api, context: context)
        if !wasFavorite {
            banner = Banner(
                message: target == nil ? "נוסף למועדפים" : "נוסף למועדפים עם מחיר יעד",
                action: target == nil ? .setTarget : nil
            )
        } else {
            banner = Banner(
                message: target.map { "מחיר היעד עודכן ל־" + PriceFormatter.string($0) } ?? "מחיר היעד הוסר",
                action: nil
            )
        }
        return true
    }

    @discardableResult
    func removeFavorite(barcode: String, api: APIClient, context: ModelContext) async -> Bool {
        guard !isUpdatingFavorite else { return false }
        isUpdatingFavorite = true
        defer { isUpdatingFavorite = false }
        do {
            try await api.removeFavorite(barcode: barcode)
        } catch {
            if !Self.isCancellation(error) {
                alertMessage = "לא הצלחנו להסיר את המוצר מהמועדפים. " + error.userMessage
            }
            return false
        }
        applyFavorite(nil)
        // Keep the tab badge right even if the refresh below fails.
        Self.deleteCachedFavorite(barcode: barcode, in: context)
        await refreshFavorites(barcode: barcode, api: api, context: context)
        banner = Banner(message: "הוסר מהמועדפים", action: nil)
        return true
    }

    /// Re-reads the favorites with the location filter of the last product load and mirrors
    /// them into the SwiftData cache (the Favorites tab badge counts its below-target rows).
    /// Before any product load there is no location yet: the server would fall back to the
    /// saved profile, so the result only updates this screen and is not cached.
    func refreshFavorites(barcode: String, api: APIClient, context: ModelContext) async {
        let location = lastLocation
        do {
            let favorites = try await api.favorites(location: location)
            if location != nil {
                CacheStore.replaceFavorites(with: favorites, in: context)
            }
            applyFavorite(favorites.first(where: { $0.barcode == barcode }))
        } catch {
            // Offline or server error: keep the state we have.
        }
    }

    private func applyFavorite(_ favorite: Favorite?) {
        isFavorite = favorite != nil
        targetPrice = favorite?.targetPrice
        belowTarget = favorite?.belowTarget ?? false
    }

    private static func deleteCachedFavorite(barcode: String, in context: ModelContext) {
        let descriptor = FetchDescriptor<CachedFavorite>(predicate: #Predicate<CachedFavorite> { $0.barcode == barcode })
        guard let rows = try? context.fetch(descriptor), !rows.isEmpty else { return }
        for row in rows {
            context.delete(row)
        }
        try? context.save()
    }

    // MARK: - Lists

    func loadLists(api: APIClient) async {
        guard listsState != .loading else { return }
        listsState = .loading
        do {
            lists = try await api.lists()
            listsState = .loaded
        } catch {
            if Self.isCancellation(error) {
                listsState = lists.isEmpty ? .idle : .loaded
            } else {
                listsState = .failed
            }
        }
    }

    /// Adds one unit to `list` (PUT sets the quantity, so the current quantity is read first).
    func add(barcode: String, to list: ShoppingListSummary, api: APIClient) async {
        guard !isAddingToList else { return }
        isAddingToList = true
        defer { isAddingToList = false }
        let name = Self.displayName(of: list.name)
        do {
            let current = try await api.list(id: list.id)
            let existing = current.items.first(where: { $0.barcode == barcode })?.qty
            let newQty = (existing ?? 0) + 1
            try await api.setListItem(listID: list.id, barcode: barcode, qty: newQty)
            if existing == nil {
                banner = Banner(message: "נוסף לרשימה ״\(name)״", action: .openLists)
            } else {
                banner = Banner(
                    message: "ברשימה ״\(name)״ יש עכשיו \(QuantityFormatter.string(newQty))",
                    action: .openLists
                )
            }
        } catch {
            if !Self.isCancellation(error) {
                alertMessage = "לא הצלחנו להוסיף לרשימה ״\(name)״. " + error.userMessage
            }
            return
        }
        await loadLists(api: api)
    }

    /// Creates a list named `rawName` and puts one unit of the product in it.
    func createList(named rawName: String, adding barcode: String, api: APIClient) async {
        let name = rawName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else {
            alertMessage = "צריך לתת שם לרשימה."
            return
        }
        guard !isAddingToList else { return }
        isAddingToList = true
        defer { isAddingToList = false }
        do {
            let created = try await api.createList(name: name)
            try await api.setListItem(listID: created.id, barcode: barcode, qty: 1)
            banner = Banner(message: "נוצרה הרשימה ״\(name)״ והמוצר נוסף אליה", action: .openLists)
        } catch {
            if !Self.isCancellation(error) {
                alertMessage = "לא הצלחנו ליצור את הרשימה. " + error.userMessage
            }
            return
        }
        await loadLists(api: api)
    }

    // MARK: - Banner

    func dismissBanner(id: UUID) {
        if banner?.id == id {
            banner = nil
        }
    }

    // MARK: - Helpers

    static func isCancellation(_ error: Error) -> Bool {
        if error is CancellationError { return true }
        if let apiError = error as? APIError, apiError.isCancelled { return true }
        return false
    }

    static func displayName(of listName: String) -> String {
        let trimmed = listName.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? "ללא שם" : trimmed
    }
}

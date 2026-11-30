import Foundation
import Observation

/// What a search result set was produced for: the query plus every setting that changes the
/// location filter. Used as the `.task(id:)` of the search screen, so editing the query or the
/// location settings re-runs the search (debounced).
struct SearchRequestKey: Hashable, Sendable {
    var text: String
    var locationMode: LocationMode
    var cityName: String?
    var radiusKm: Double
    var channels: [StoreChannel]
}

/// State of the search screen: first page, pagination and errors.
///
/// Every new search bumps `generation`; responses of an older generation (a page that was still
/// loading when the user kept typing) are dropped.
@MainActor
@Observable
final class SearchResultsModel {
    enum Phase: Equatable {
        /// Nothing searched yet (or the query is too short).
        case idle
        /// First page loading and nothing to show yet.
        case loading
        case loaded
        case failed
    }

    static let pageSize = 20

    private(set) var phase: Phase = .idle
    private(set) var items: [SearchItem] = []
    private(set) var total = 0
    private(set) var error: Error?
    /// A first-page request is running (old results may still be on screen).
    private(set) var isSearching = false
    private(set) var isLoadingMore = false
    private(set) var loadMoreFailed = false
    /// The query the current `items` belong to.
    private(set) var activeQuery = ""
    /// False when the last search ran without any location (all stores in the country).
    private(set) var searchedWithPlace = false

    @ObservationIgnored private var loadedKey: SearchRequestKey?
    @ObservationIgnored private var location = LocationQuery.anywhere
    @ObservationIgnored private var nextOffset = 0
    @ObservationIgnored private var generation = 0

    var hasMore: Bool {
        phase == .loaded && items.count < total
    }

    /// True when the results on screen already answer `key` (skip re-running on re-appear).
    func hasResults(for key: SearchRequestKey) -> Bool {
        phase == .loaded && !isSearching && loadedKey == key
    }

    /// Clears everything (query emptied or too short).
    func reset() {
        generation += 1
        phase = .idle
        items = []
        total = 0
        error = nil
        isSearching = false
        isLoadingMore = false
        loadMoreFailed = false
        activeQuery = ""
        searchedWithPlace = false
        loadedKey = nil
        nextOffset = 0
    }

    /// Loads the first page for `text`. Old results stay visible while it runs.
    func search(_ text: String, key: SearchRequestKey, location: LocationQuery, api: APIClient) async {
        generation += 1
        let current = generation
        self.location = location
        loadedKey = nil
        error = nil
        loadMoreFailed = false
        isLoadingMore = false
        isSearching = true
        if items.isEmpty || phase != .loaded {
            phase = .loading
        }
        do {
            let response = try await api.search(text, location: location, limit: Self.pageSize, offset: 0)
            guard current == generation else { return }
            let unique = Self.deduplicated(response.items, excluding: [])
            items = unique
            nextOffset = response.items.count
            total = response.items.isEmpty ? 0 : max(response.total, unique.count)
            activeQuery = text
            searchedWithPlace = location.hasPlace
            loadedKey = key
            isSearching = false
            phase = .loaded
        } catch {
            guard current == generation else { return }
            isSearching = false
            if Self.isCancellation(error) {
                // The view went away mid-request; the next appearance runs the search again.
                if phase == .loading { phase = .idle }
                return
            }
            self.error = APIError.wrap(error)
            phase = .failed
        }
    }

    /// Loads the next page (called when the end of the list becomes visible).
    func loadMore(api: APIClient) async {
        guard hasMore, !isLoadingMore, !isSearching else { return }
        let current = generation
        let query = activeQuery
        let offset = nextOffset
        isLoadingMore = true
        loadMoreFailed = false
        do {
            let response = try await api.search(query, location: location, limit: Self.pageSize, offset: offset)
            guard current == generation else { return }
            let known = Set(items.map(\.barcode))
            items += Self.deduplicated(response.items, excluding: known)
            nextOffset = offset + response.items.count
            if response.items.isEmpty {
                // The server has nothing more even though `total` said so: stop paging.
                total = items.count
            } else {
                total = max(response.total, items.count)
            }
            isLoadingMore = false
        } catch {
            guard current == generation else { return }
            isLoadingMore = false
            if !Self.isCancellation(error) {
                loadMoreFailed = true
            }
        }
    }

    /// Lets a retry button try the next page again.
    func clearLoadMoreFailure() {
        loadMoreFailed = false
    }

    // MARK: - Helpers

    static func isCancellation(_ error: Error) -> Bool {
        if error is CancellationError { return true }
        if let apiError = error as? APIError, apiError.isCancelled { return true }
        return false
    }

    /// Drops repeated barcodes (ForEach needs unique ids).
    private static func deduplicated(_ incoming: [SearchItem], excluding known: Set<String>) -> [SearchItem] {
        var seen = known
        var result: [SearchItem] = []
        result.reserveCapacity(incoming.count)
        for item in incoming where !seen.contains(item.barcode) {
            seen.insert(item.barcode)
            result.append(item)
        }
        return result
    }
}

import SwiftData
import SwiftUI

/// Route of the search tab's navigation stack.
struct SearchProductRoute: Hashable {
    let barcode: String
    let name: String
}

/// Tab "חיפוש": debounced product search with recent searches, paginated results and
/// navigation to the product screen.
struct SearchTab: View {
    @Environment(AppSettings.self) private var settings
    @Environment(LocationService.self) private var location
    @Environment(AppNavigation.self) private var navigation
    @Environment(\.apiClient) private var api
    @Environment(\.modelContext) private var modelContext

    @Query(sort: \RecentSearch.searchedAt, order: .reverse) private var recentSearches: [RecentSearch]

    @State private var model = SearchResultsModel()
    @State private var queryText = ""
    @State private var path: [SearchProductRoute] = []

    /// Shorter queries are not sent (one Hebrew letter matches half the catalog).
    private static let minimumQueryLength = 2
    private static let debounce: Duration = .milliseconds(350)

    init() {}

    var body: some View {
        NavigationStack(path: $path) {
            content
                .navigationTitle("חיפוש")
                .navigationBarTitleDisplayMode(.large)
                .searchable(
                    text: $queryText,
                    placement: .navigationBarDrawer(displayMode: .always),
                    prompt: "חיפוש מוצר, מותג או ברקוד"
                )
                .autocorrectionDisabled()
                .onSubmit(of: .search) {
                    CacheStore.recordSearch(trimmedQuery, in: modelContext)
                }
                .task(id: requestKey) {
                    await runSearch(requestKey, debounced: true, force: false)
                }
                .task {
                    // Warm up the GPS fix without prompting, so the first search is not delayed.
                    if settings.locationMode == .gps, location.isAuthorized {
                        _ = await location.currentLocationIfAvailable()
                    }
                }
                .onChange(of: path) { oldPath, newPath in
                    // Opening a result counts as using that search.
                    if newPath.count > oldPath.count, !model.activeQuery.isEmpty {
                        CacheStore.recordSearch(model.activeQuery, in: modelContext)
                    }
                }
                .navigationDestination(for: SearchProductRoute.self) { route in
                    ProductDetailView(barcode: route.barcode, placeholderName: route.name)
                }
                .themeScreenBackground()
        }
    }

    // MARK: - Content

    @ViewBuilder
    private var content: some View {
        if trimmedQuery.count < Self.minimumQueryLength {
            idleContent
        } else {
            switch model.phase {
            case .idle, .loading:
                LoadingView(style: .list(rows: 7))
            case .failed:
                ErrorStateView(error: model.error ?? (APIError.cancelled as Error)) {
                    await runSearch(requestKey, debounced: false, force: true)
                }
            case .loaded:
                if model.items.isEmpty {
                    if model.isSearching {
                        LoadingView(style: .list(rows: 7))
                    } else {
                        // Search matches the whole catalog; the place only fills the prices,
                        // so no result means no such product anywhere, whatever the radius.
                        EmptyStateView(
                            systemImage: "magnifyingglass",
                            title: "לא מצאנו את ״\(model.activeQuery)״",
                            message: "נסו מילה אחרת, שם של מותג או ברקוד מלא."
                        )
                    }
                } else {
                    resultsList
                }
            }
        }
    }

    @ViewBuilder
    private var idleContent: some View {
        if recentSearches.isEmpty {
            EmptyStateView(
                systemImage: "cart",
                title: "מה קונים היום?",
                message: "חפשו מוצר לפי שם, מותג או ברקוד, ונראה לכם איפה הוא הכי זול באזור שלכם."
            )
        } else {
            List {
                Section {
                    ForEach(recentSearches) { recent in
                        Button {
                            queryText = recent.query
                            CacheStore.recordSearch(recent.query, in: modelContext)
                        } label: {
                            HStack(spacing: Theme.Spacing.m) {
                                Image(systemName: "clock.arrow.circlepath")
                                    .foregroundStyle(Theme.Colors.muted)
                                    .accessibilityHidden(true)
                                Text(recent.query)
                                    .font(Theme.Typography.body)
                                    .foregroundStyle(Theme.Colors.ink)
                                    .lineLimit(1)
                                Spacer(minLength: 0)
                                Image(systemName: "arrow.up.backward")
                                    .imageScale(.small)
                                    .foregroundStyle(Theme.Colors.muted)
                                    .accessibilityHidden(true)
                            }
                            .frame(minHeight: Theme.Metrics.minHitTarget)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("חיפוש אחרון: " + recent.query)
                    }
                    .onDelete(perform: deleteRecentSearches)
                } header: {
                    HStack {
                        Text("חיפושים אחרונים")
                        Spacer()
                        Button("ניקוי") {
                            CacheStore.clearRecentSearches(in: modelContext)
                        }
                        .font(Theme.Typography.subheadline)
                        .foregroundStyle(Theme.Colors.ink)
                        .accessibilityLabel("ניקוי החיפושים האחרונים")
                    }
                }
            }
            .listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            .scrollDismissesKeyboard(.immediately)
        }
    }

    private var resultsList: some View {
        List {
            Section {
                ForEach(model.items) { item in
                    NavigationLink(value: SearchProductRoute(barcode: item.barcode, name: item.nameHe)) {
                        SearchResultRow(item: item)
                    }
                }
                if model.hasMore {
                    paginationFooter
                        .id(model.items.count)
                }
            } header: {
                resultsHeader
            }
        }
        .listStyle(.plain)
        .scrollDismissesKeyboard(.immediately)
        .refreshable {
            await runSearch(requestKey, debounced: false, force: true)
        }
    }

    @ViewBuilder
    private var paginationFooter: some View {
        if model.loadMoreFailed {
            Button {
                model.clearLoadMoreFailure()
                Task { await model.loadMore(api: api) }
            } label: {
                Label("טעינת תוצאות נוספות נכשלה. נסו שוב", systemImage: "arrow.clockwise")
                    .font(Theme.Typography.subheadline)
                    .foregroundStyle(Theme.Colors.ink)
                    .frame(maxWidth: .infinity, minHeight: Theme.Metrics.minHitTarget)
            }
            .buttonStyle(.plain)
        } else {
            HStack {
                Spacer()
                ProgressView()
                    .accessibilityLabel("טוען תוצאות נוספות")
                Spacer()
            }
            .frame(minHeight: Theme.Metrics.minHitTarget)
            .listRowSeparator(.hidden)
            .onAppear {
                Task { await model.loadMore(api: api) }
            }
        }
    }

    private var resultsHeader: some View {
        HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.s) {
            VStack(alignment: .leading, spacing: Theme.Spacing.xxs) {
                Text(resultsCountText)
                    .font(Theme.Typography.captionEmphasis)
                    .foregroundStyle(Theme.Colors.ink)
                Text(locationText)
                    .font(Theme.Typography.caption)
                    .foregroundStyle(Theme.Colors.muted)
                    .lineLimit(1)
                if noPricesInArea {
                    Text("לאף אחד מהמוצרים אין כרגע מחיר באזור שבחרת. אפשר להגדיל את הרדיוס או להוסיף קנייה באתר.")
                        .font(Theme.Typography.caption)
                        .foregroundStyle(Theme.Colors.ink)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if model.isSearching {
                ProgressView()
                    .controlSize(.small)
                    .accessibilityLabel("מחפש")
            }
            Button("שינוי אזור") { openSettings() }
            .font(Theme.Typography.caption)
            .foregroundStyle(Theme.Colors.ink)
            .underline()
        }
        .textCase(nil)
        .padding(.vertical, Theme.Spacing.xs)
    }

    // MARK: - Derived values

    private var trimmedQuery: String {
        queryText.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private var requestKey: SearchRequestKey {
        SearchRequestKey(
            text: trimmedQuery,
            locationMode: settings.locationMode,
            cityName: settings.cityName,
            radiusKm: settings.radiusKm,
            channels: settings.orderedChannels
        )
    }

    private var resultsCountText: String {
        switch model.total {
        case 1: return "מוצר אחד"
        default: return "\(model.total) מוצרים"
        }
    }

    /// Results were found, but no store in the chosen place sells any of the loaded ones.
    private var noPricesInArea: Bool {
        model.searchedWithPlace && !model.items.isEmpty && model.items.allSatisfy { $0.minPrice == nil }
    }

    private var locationText: String {
        if !model.searchedWithPlace {
            if settings.locationMode == .gps, location.isDenied {
                return "אין הרשאת מיקום · מחירים מכל הארץ"
            }
            return "מחירים מכל הארץ"
        }
        return "מחירים לפי " + settings.locationSummary
    }

    // MARK: - Actions

    private func runSearch(_ key: SearchRequestKey, debounced: Bool, force: Bool) async {
        guard key.text.count >= Self.minimumQueryLength else {
            if model.phase != .idle || !model.items.isEmpty {
                model.reset()
            }
            return
        }
        if !force, model.hasResults(for: key) { return }
        if debounced {
            do {
                try await Task.sleep(for: Self.debounce)
            } catch {
                return
            }
        }
        let coordinate: Coordinate?
        if settings.locationMode == .gps {
            coordinate = await location.currentLocationIfAvailable()
        } else {
            coordinate = nil
        }
        if Task.isCancelled { return }
        let query = settings.locationQuery(currentLocation: coordinate)
        await model.search(key.text, key: key, location: query, api: api)
    }

    private func openSettings() {
        navigation.selectedTab = .settings
    }

    private func deleteRecentSearches(at offsets: IndexSet) {
        for index in offsets where recentSearches.indices.contains(index) {
            modelContext.delete(recentSearches[index])
        }
        try? modelContext.save()
    }
}

import SwiftData
import SwiftUI

/// Search sheet for adding products to a list. Tapping a result adds it (or +1 if it is
/// already in the list); the sheet stays open so several products can be added in a row.
struct ListAddItemSheet: View {
    /// The list being edited (observable: rows show the quantity already in the list).
    let model: ListDetailModel

    @Environment(\.apiClient) private var api
    @Environment(\.dismiss) private var dismiss
    @Environment(\.modelContext) private var modelContext
    @Environment(AppSettings.self) private var settings
    @Environment(LocationService.self) private var location

    @State private var query = ""
    @State private var results: [SearchItem] = []
    @State private var total = 0
    @State private var shownQuery = ""
    @State private var isSearching = false
    @State private var isLoadingMore = false
    @State private var searchError: APIError?
    @State private var locationQuery: LocationQuery?
    @State private var addingBarcodes: Set<String> = []
    @State private var retryToken = 0

    private static let pageSize = 30
    private static let minQueryLength = 2

    init(model: ListDetailModel) {
        self.model = model
    }

    var body: some View {
        NavigationStack {
            content
                .themeScreenBackground()
                .navigationTitle("הוספה לרשימה")
                .navigationBarTitleDisplayMode(.inline)
                .searchable(
                    text: $query,
                    placement: .navigationBarDrawer(displayMode: .always),
                    prompt: "שם מוצר, יצרן או ברקוד"
                )
                .onSubmit(of: .search) {
                    CacheStore.recordSearch(query, in: modelContext)
                }
                .toolbar {
                    ToolbarItem(placement: .confirmationAction) {
                        Button("סיום") { dismiss() }
                            .fontWeight(.semibold)
                    }
                }
                .task(id: SearchKey(query: query, retry: retryToken)) {
                    await debouncedSearch()
                }
        }
        .sensoryFeedback(.success, trigger: model.addCount)
        .presentationDragIndicator(.visible)
        .environment(\.layoutDirection, .rightToLeft)
        .environment(\.locale, AppLocale.hebrew)
    }

    // MARK: - Content

    private var trimmedQuery: String {
        query.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    @ViewBuilder
    private var content: some View {
        if trimmedQuery.count < Self.minQueryLength {
            EmptyStateView(
                systemImage: "magnifyingglass",
                title: "חפשו מוצר להוספה",
                message: "הקלידו שם מוצר, יצרן או ברקוד. כל לחיצה על תוצאה מוסיפה אותה לרשימה."
            )
        } else if let searchError, results.isEmpty {
            ErrorStateView(error: searchError) {
                retryToken += 1
            }
        } else if results.isEmpty {
            if isSearching || shownQuery != trimmedQuery {
                LoadingView(style: .list(rows: 6))
            } else {
                EmptyStateView(
                    systemImage: "magnifyingglass",
                    title: "לא מצאנו מוצרים",
                    message: "נסו שם אחר, שם יצרן או את הברקוד שעל האריזה"
                )
            }
        } else {
            List {
                Section {
                    ForEach(results) { item in
                        Button {
                            Task { await add(item) }
                        } label: {
                            ListSearchResultRow(
                                item: item,
                                qtyInList: model.quantity(of: item.barcode),
                                isAdding: addingBarcodes.contains(item.barcode)
                            )
                        }
                        .buttonStyle(.plain)
                        .disabled(addingBarcodes.contains(item.barcode))
                        .onAppear {
                            if item.barcode == results.last?.barcode {
                                Task { await loadMore() }
                            }
                        }
                    }
                    if isLoadingMore {
                        HStack {
                            Spacer()
                            ProgressView()
                            Spacer()
                        }
                        .frame(minHeight: Theme.Metrics.minHitTarget)
                        .accessibilityLabel("טוען עוד תוצאות")
                    }
                } header: {
                    Text(resultsHeader)
                } footer: {
                    Text("המחירים לפי \(settings.locationSummary).")
                        .font(Theme.Typography.footnote)
                        .foregroundStyle(Theme.Colors.muted)
                }
            }
            .listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            .scrollDismissesKeyboard(.immediately)
            .opacity(isSearching ? 0.6 : 1)
            .animation(.easeOut(duration: 0.15), value: isSearching)
        }
    }

    private var resultsHeader: String {
        switch total {
        case 0, 1: return results.count == 1 ? "תוצאה אחת" : "\(results.count) תוצאות"
        default: return "\(total) תוצאות"
        }
    }

    // MARK: - Search

    private struct SearchKey: Hashable {
        var query: String
        var retry: Int
    }

    private func debouncedSearch() async {
        let text = trimmedQuery
        guard text.count >= Self.minQueryLength else {
            results = []
            total = 0
            shownQuery = ""
            searchError = nil
            isSearching = false
            return
        }
        do {
            try await Task.sleep(for: .milliseconds(300))
        } catch {
            return
        }
        isSearching = true
        let filter = await resolvedLocation()
        do {
            let response = try await api.search(text, location: filter, limit: Self.pageSize, offset: 0)
            guard !Task.isCancelled else { return }
            results = response.items
            total = response.total
            shownQuery = text
            searchError = nil
            isSearching = false
        } catch {
            let apiError = APIError.wrap(error)
            // A newer query cancelled this one; its own task updates the screen.
            guard !apiError.isCancelled, !Task.isCancelled else { return }
            results = []
            total = 0
            shownQuery = text
            searchError = apiError
            isSearching = false
        }
    }

    private func loadMore() async {
        guard !isLoadingMore, !isSearching, results.count < total, !shownQuery.isEmpty else { return }
        isLoadingMore = true
        defer { isLoadingMore = false }
        let text = shownQuery
        let filter = await resolvedLocation()
        do {
            let response = try await api.search(text, location: filter, limit: Self.pageSize, offset: results.count)
            guard text == shownQuery else { return }
            let known = Set(results.map(\.barcode))
            let fresh = response.items.filter { !known.contains($0.barcode) }
            if fresh.isEmpty {
                // Nothing new: stop paging instead of asking again on every scroll.
                total = results.count
            } else {
                results.append(contentsOf: fresh)
                total = max(response.total, results.count)
            }
        } catch {
            // Paging errors are silent; the results already shown stay usable.
        }
    }

    /// Location filter of the Settings tab, resolved once per sheet (GPS asks once).
    private func resolvedLocation() async -> LocationQuery {
        if let locationQuery { return locationQuery }
        let coordinate = settings.locationMode == .gps ? await location.currentLocationIfAvailable() : nil
        let resolved = settings.locationQuery(currentLocation: coordinate)
        locationQuery = resolved
        return resolved
    }

    private func add(_ item: SearchItem) async {
        guard !addingBarcodes.contains(item.barcode) else { return }
        addingBarcodes.insert(item.barcode)
        await model.add(item, api: api)
        addingBarcodes.remove(item.barcode)
    }
}

/// One search result in the add sheet, with its state in the list.
private struct ListSearchResultRow: View {
    let item: SearchItem
    let qtyInList: Decimal?
    let isAdding: Bool

    var body: some View {
        HStack(alignment: .center, spacing: Theme.Spacing.m) {
            VStack(alignment: .leading, spacing: Theme.Spacing.xxs) {
                Text(item.nameHe.isEmpty ? item.barcode : item.nameHe)
                    .font(Theme.Typography.body)
                    .foregroundStyle(Theme.Colors.ink)
                    .lineLimit(2)
                    .multilineTextAlignment(.leading)
                if let details = detailsLine {
                    Text(details)
                        .font(Theme.Typography.caption)
                        .foregroundStyle(Theme.Colors.muted)
                        .lineLimit(1)
                }
                Text(priceLine)
                    .font(Theme.Typography.captionEmphasis.monospacedDigit())
                    .foregroundStyle(item.minPrice == nil ? Theme.Colors.muted : Theme.Colors.ink)
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            trailing
                .frame(minWidth: Theme.Metrics.minHitTarget, minHeight: Theme.Metrics.minHitTarget)
        }
        .padding(.vertical, Theme.Spacing.xxs)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityHint(qtyInList == nil ? "לחיצה מוסיפה לרשימה" : "לחיצה מוסיפה עוד יחידה")
    }

    @ViewBuilder
    private var trailing: some View {
        if isAdding {
            ProgressView()
        } else if let qtyInList {
            VStack(spacing: Theme.Spacing.xxs) {
                Image(systemName: "checkmark.circle.fill")
                    .font(.title3)
                    .foregroundStyle(Theme.Colors.success)
                Text("ברשימה " + QuantityFormatter.times(qtyInList))
                    .font(Theme.Typography.badge)
                    .foregroundStyle(Theme.Colors.success)
                    .lineLimit(1)
                    .fixedSize()
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("כבר ברשימה, כמות \(QuantityFormatter.string(qtyInList))")
        } else {
            Image(systemName: "plus.circle.fill")
                .font(.title2)
                .foregroundStyle(Theme.Colors.tint)
                .accessibilityLabel("הוספה")
        }
    }

    /// "תנובה · 1 ליטר"
    private var detailsLine: String? {
        var parts: [String] = []
        if let manufacturer = item.manufacturer?.trimmingCharacters(in: .whitespaces), !manufacturer.isEmpty {
            parts.append(manufacturer)
        }
        if let unitQty = item.unitQty, unitQty > 0 {
            if let unitType = item.unitType, !unitType.isEmpty {
                parts.append(QuantityFormatter.string(unitQty) + " " + unitType)
            }
        }
        if item.isInternalCode {
            parts.append("קוד פנימי של הרשת")
        }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    private var priceLine: String {
        guard item.minPrice != nil || item.maxPrice != nil else { return "אין מחיר באזור שבחרתם" }
        let range = PriceFormatter.range(min: item.minPrice, max: item.maxPrice)
        if item.storeCount > 0 {
            return range + " · " + (item.storeCount == 1 ? "סניף אחד" : "\(item.storeCount) סניפים")
        }
        return range
    }
}

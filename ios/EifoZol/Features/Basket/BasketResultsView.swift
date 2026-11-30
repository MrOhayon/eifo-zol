import SwiftData
import SwiftUI

/// "איפה הכי זול?" results for a shopping list: stores ranked by score (total + penalty for
/// missing items), each as a receipt, with savings vs the most expensive store shown.
/// The last result per list is cached for offline display.
struct BasketResultsView: View {
    private let listName: String
    private let items: [ShoppingListItem]

    @Environment(\.apiClient) private var api
    @Environment(\.modelContext) private var modelContext
    @Environment(AppSettings.self) private var settings
    @Environment(LocationService.self) private var location
    @Environment(AppNavigation.self) private var navigation

    @State private var model: BasketResultsModel
    /// Stores whose expanded state differs from the default (only the cheapest starts expanded).
    @State private var toggledStores: Set<Int> = []

    /// - Parameters:
    ///   - items: the list's items, used to name missing barcodes (may be empty for a cached view).
    init(listID: String, listName: String, items: [ShoppingListItem]) {
        self.listName = listName
        self.items = items
        _model = State(initialValue: BasketResultsModel(listID: listID))
    }

    private var filterKey: BasketFilterKey {
        BasketFilterKey(
            serverURL: settings.serverURLString,
            locationMode: settings.locationMode,
            cityName: settings.cityName,
            radiusKm: settings.radiusKm,
            channels: settings.orderedChannels,
            clubChains: settings.clubChainIDs
        )
    }

    var body: some View {
        content
            .themeScreenBackground()
            .navigationTitle("איפה הכי זול?")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    if model.isLoading {
                        ProgressView()
                            .accessibilityLabel("מעדכן")
                    } else {
                        Button {
                            Task { await reload(force: true) }
                        } label: {
                            Label("רענון", systemImage: "arrow.clockwise")
                        }
                    }
                }
            }
            .task(id: filterKey) {
                await reload(force: false)
            }
    }

    // MARK: - Content

    @ViewBuilder
    private var content: some View {
        if let response = model.response {
            if response.stores.isEmpty {
                noStoresView
            } else {
                results(response)
            }
        } else if model.isLoading {
            ScrollView {
                LoadingView(style: .receipt)
                    .padding(Theme.Spacing.screen)
            }
        } else if let error = model.loadError {
            ErrorStateView(error: error) {
                await reload(force: true)
            }
        } else {
            ScrollView {
                LoadingView(style: .receipt)
                    .padding(Theme.Spacing.screen)
            }
        }
    }

    private var noStoresView: some View {
        EmptyStateView(
            systemImage: "mappin.slash",
            title: "לא מצאנו סניפים באזור",
            message: "אף סניף ברדיוס שבחרתם לא מוכר את המוצרים ברשימה. נסו להגדיל את הרדיוס או לבחור עיר אחרת.",
            actionTitle: "שינוי אזור"
        ) {
            navigation.selectedTab = .settings
        }
    }

    private func results(_ response: BasketResponse) -> some View {
        let names = BasketInsights.names(listItems: items, response: response)
        let bestScore = response.stores.first?.score ?? 0
        let itemsCount = max(response.itemsCount, items.count)
        return ScrollView {
            LazyVStack(alignment: .leading, spacing: Theme.Spacing.l) {
                banners

                if let best = response.stores.first {
                    BasketSummaryCard(
                        listName: listName,
                        best: best,
                        itemsCount: itemsCount,
                        savings: BasketInsights.savings(in: response),
                        storeCount: response.stores.count,
                        names: names,
                        locationSummary: settings.locationSummary,
                        clubCount: settings.clubChainIDs.count,
                        onChangeArea: { navigation.selectedTab = .settings }
                    )
                }

                if let perItem = BasketInsights.penaltyPerItem(in: response) {
                    BasketPenaltyNote(perItem: perItem)
                }

                SectionHeader(
                    "דירוג הסניפים",
                    subtitle: response.stores.count == 1 ? "סניף אחד" : "\(response.stores.count) סניפים, מהזול ליקר"
                )

                ForEach(Array(response.stores.enumerated()), id: \.element.id) { index, store in
                    BasketStoreReceipt(
                        rank: index + 1,
                        basket: store,
                        bestScore: bestScore,
                        itemsCount: itemsCount,
                        names: names,
                        isExpanded: isExpanded(store, rank: index + 1),
                        onToggle: { toggle(store) }
                    )
                }

                Text("מוצגים עד 20 הסניפים המובילים לפי הסכום לתשלום ועוד קנס על מוצרים חסרים. המחירים לפי הקבצים שהרשתות מפרסמות לפי חוק שקיפות המחירים, ועשויים להשתנות בקופה.")
                    .font(Theme.Typography.footnote)
                    .foregroundStyle(Theme.Colors.muted)
                    .padding(.top, Theme.Spacing.s)
            }
            .padding(.horizontal, Theme.Spacing.screen)
            .padding(.vertical, Theme.Spacing.l)
        }
        .refreshable {
            await reload(force: true)
        }
    }

    @ViewBuilder
    private var banners: some View {
        if model.isShowingCache, let savedAt = model.savedAt {
            if model.loadError?.isConnectivityProblem == true {
                BasketNoticeBanner(
                    systemImage: "wifi.slash",
                    text: "אין חיבור לשרת. מוצגת התוצאה השמורה · " + DateFormatting.updated(savedAt),
                    tone: .warning
                )
            } else if let error = model.loadError {
                BasketNoticeBanner(
                    systemImage: "exclamationmark.triangle",
                    text: error.userMessage + " מוצגת התוצאה השמורה · " + DateFormatting.updated(savedAt),
                    tone: .warning
                )
            } else {
                BasketNoticeBanner(
                    systemImage: "clock.arrow.circlepath",
                    text: "מעדכן מחירים… בינתיים מוצגת התוצאה השמורה · " + DateFormatting.updated(savedAt),
                    tone: .info
                )
            }
        } else if let error = model.loadError {
            // A refresh failed while fresh results are on screen.
            BasketNoticeBanner(
                systemImage: "exclamationmark.triangle",
                text: "הרענון נכשל: " + error.userMessage,
                tone: .warning
            )
        }

        if let used = model.usedLocation, !used.hasPlace {
            Button {
                navigation.selectedTab = .settings
            } label: {
                BasketNoticeBanner(
                    systemImage: "location.slash",
                    text: settings.locationMode == .gps
                        ? "לא הצלחנו לקבל מיקום ולא נבחרה עיר, ולכן ייתכן שהסניפים אינם באזור שלכם. אפשר לאשר גישה למיקום או לבחור עיר בהגדרות."
                        : "לא נבחרה עיר, ולכן ייתכן שהסניפים אינם באזור שלכם. לחצו כאן לבחירת עיר.",
                    tone: .info
                )
            }
            .buttonStyle(.plain)
        }
    }

    // MARK: - Actions

    private func reload(force: Bool) async {
        let key = filterKey
        guard force || model.needsLoad(for: key) else { return }
        model.showCacheIfEmpty(in: modelContext)
        let coordinate = settings.locationMode == .gps ? await location.currentLocationIfAvailable() : nil
        var query = settings.locationQuery(currentLocation: coordinate)
        // The list-basket endpoint fills omitted fields from the saved profile, so always send
        // the channels chosen in Settings (locationQuery drops them when both are selected).
        query.channels = settings.orderedChannels
        await model.load(
            api: api,
            query: query,
            clubChains: settings.clubChainIDs,
            key: key,
            context: modelContext
        )
    }

    private func isExpanded(_ store: BasketStore, rank: Int) -> Bool {
        (rank == 1) != toggledStores.contains(store.id)
    }

    private func toggle(_ store: BasketStore) {
        withAnimation(.snappy(duration: 0.25)) {
            if toggledStores.contains(store.id) {
                toggledStores.remove(store.id)
            } else {
                toggledStores.insert(store.id)
            }
        }
    }
}

// MARK: - Summary

/// Top card: the cheapest store, its total, savings and the filter used.
private struct BasketSummaryCard: View {
    let listName: String
    let best: BasketStore
    let itemsCount: Int
    let savings: BasketInsights.Savings?
    let storeCount: Int
    let names: [String: String]
    let locationSummary: String
    let clubCount: Int
    let onChangeArea: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.m) {
            Text(listName.isEmpty ? "הסל הזול ביותר" : "הסל הזול ביותר ל\"\(listName)\"")
                .font(Theme.Typography.subheadline)
                .foregroundStyle(Theme.Colors.muted)

            HStack(alignment: .center, spacing: Theme.Spacing.m) {
                ChainBadge(chainId: best.store.chainId, name: best.store.chainName, style: .monogram)
                VStack(alignment: .leading, spacing: Theme.Spacing.xxs) {
                    Text(best.store.displayName)
                        .font(Theme.Typography.title2)
                        .foregroundStyle(Theme.Colors.ink)
                        .lineLimit(2)
                    Text(availabilityText)
                        .font(Theme.Typography.subheadline)
                        .foregroundStyle(best.missing.isEmpty ? Theme.Colors.muted : Theme.Colors.sale)
                }
                Spacer(minLength: 0)
            }

            PriceTag(price: best.total, size: .large)
                .accessibilityLabel("סה״כ לתשלום " + Theme.priceAccessibilityLabel(best.total))

            if let savings {
                HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.xs) {
                    Image(systemName: "arrow.down.circle.fill")
                        .foregroundStyle(Theme.Colors.success)
                        .accessibilityHidden(true)
                    Text(savingsText(savings))
                        .font(Theme.Typography.bodyEmphasis)
                        .foregroundStyle(Theme.Colors.success)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .accessibilityElement(children: .combine)
            }

            if !best.missing.isEmpty {
                Text("חסר בסניף: " + best.missing.map { BasketInsights.name(of: $0, in: names) }.joined(separator: ", "))
                    .font(Theme.Typography.footnote)
                    .foregroundStyle(Theme.Colors.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }

            Divider()

            Button(action: onChangeArea) {
                HStack(spacing: Theme.Spacing.xs) {
                    Image(systemName: "slider.horizontal.3")
                        .accessibilityHidden(true)
                    Text(filterText)
                        .multilineTextAlignment(.leading)
                    Spacer(minLength: 0)
                    Text("שינוי")
                        .fontWeight(.semibold)
                        .foregroundStyle(Theme.Colors.tint)
                }
                .font(Theme.Typography.footnote)
                .foregroundStyle(Theme.Colors.muted)
                .frame(minHeight: Theme.Metrics.minHitTarget)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("סינון: \(filterText). שינוי בהגדרות")
        }
        .themeCard()
    }

    private var availabilityText: String {
        let available = best.availableCount
        let total = max(itemsCount, available + best.missing.count)
        if best.missing.isEmpty {
            return total == 1 ? "המוצר נמצא בסניף" : "כל \(total) המוצרים נמצאים בסניף"
        }
        return "\(available) מתוך \(total) מוצרים נמצאים בסניף"
    }

    private func savingsText(_ savings: BasketInsights.Savings) -> String {
        let amount = PriceFormatter.string(savings.amount)
        let other = savings.comparedWith.store.displayName
        let count = savings.comparedCount
        if savings.isSameItems {
            let scope = count > 2 ? "היקר מבין \(count) סניפים עם אותם מוצרים" : "הסניף השני עם אותם מוצרים"
            return "חיסכון של \(amount) לעומת \(scope) (\(other))"
        }
        let scope = count > 2 ? "היקר מבין \(count) הסניפים שהושוו" : "הסניף השני"
        return "זול ב־\(amount) בדירוג (כולל קנס על מוצרים חסרים) לעומת \(scope) (\(other))"
    }

    private var filterText: String {
        var parts = [locationSummary]
        switch clubCount {
        case 0: parts.append("בלי מחירי מועדון")
        case 1: parts.append("מועדון ברשת אחת")
        default: parts.append("מועדון ב־\(clubCount) רשתות")
        }
        return parts.joined(separator: " · ")
    }
}

// MARK: - Notes and banners

/// Explains the missing-item penalty used for ranking.
private struct BasketPenaltyNote: View {
    let perItem: Decimal

    var body: some View {
        HStack(alignment: .top, spacing: Theme.Spacing.s) {
            Image(systemName: "info.circle")
                .foregroundStyle(Theme.Colors.muted)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: Theme.Spacing.xxs) {
                Text("איך מדרגים סניף שחסרים בו מוצרים?")
                    .font(Theme.Typography.captionEmphasis)
                    .foregroundStyle(Theme.Colors.ink)
                Text("לכל מוצר חסר נוסף לדירוג קנס של \(PriceFormatter.string(perItem)), כדי שסל חלקי לא ייראה זול רק כי חסרים בו מוצרים. הקנס משמש רק לדירוג ולא נוסף לסכום לתשלום.")
                    .font(Theme.Typography.caption)
                    .foregroundStyle(Theme.Colors.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
        }
        .padding(Theme.Spacing.m)
        .background(Theme.Colors.panel, in: RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous))
        .accessibilityElement(children: .combine)
    }
}

/// Inline status banner (cached result, failed refresh, no location).
private struct BasketNoticeBanner: View {
    enum Tone {
        case info
        case warning
    }

    let systemImage: String
    let text: String
    let tone: Tone

    var body: some View {
        HStack(alignment: .top, spacing: Theme.Spacing.s) {
            Image(systemName: systemImage)
                .foregroundStyle(tone == .warning ? Theme.Colors.sale : Theme.Colors.ink)
                .accessibilityHidden(true)
            Text(text)
                .font(Theme.Typography.footnote)
                .foregroundStyle(Theme.Colors.ink)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(Theme.Spacing.m)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .fill(tone == .warning ? Theme.Colors.panel : Theme.Colors.tag.opacity(0.35))
        )
        .overlay(
            RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .strokeBorder(tone == .warning ? Theme.Colors.sale.opacity(0.5) : Theme.Colors.tagEdge, lineWidth: Theme.Metrics.hairline)
        )
        .accessibilityElement(children: .combine)
    }
}

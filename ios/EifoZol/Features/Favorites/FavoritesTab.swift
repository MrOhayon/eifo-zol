import SwiftData
import SwiftUI

/// Navigation value for opening a favorite's product screen.
struct FavoritesProductRoute: Hashable {
    let barcode: String
}

/// "מועדפים" tab: followed products with their current minimum price, target price and the
/// in-app "below target" alert (contracts §0, §6).
struct FavoritesTab: View {
    @Environment(\.apiClient) private var api
    @Environment(\.modelContext) private var modelContext
    @Environment(AppNavigation.self) private var navigation
    @Environment(AppSettings.self) private var settings
    @Environment(LocationService.self) private var location

    @State private var model = FavoritesModel()
    @State private var path: [FavoritesProductRoute] = []
    @State private var editing: Favorite?

    init() {}

    var body: some View {
        NavigationStack(path: $path) {
            content
                .themeScreenBackground()
                .navigationTitle(AppTab.favorites.title)
                .navigationDestination(for: FavoritesProductRoute.self) { route in
                    ProductDetailView(barcode: route.barcode)
                }
                .refreshable {
                    await reload()
                }
        }
        .task {
            await reload()
        }
        .onChange(of: navigation.selectedTab) { _, tab in
            // Favorites may have been added or changed from another tab.
            guard tab == .favorites else { return }
            Task { await reload() }
        }
        .onChange(of: path) { oldPath, newPath in
            // Back from the product screen, where the heart or target may have changed.
            guard newPath.count < oldPath.count else { return }
            Task { await reload() }
        }
        .sheet(item: $editing) { favorite in
            FavoriteTargetEditor(favorite: favorite) { target in
                try await model.setTarget(target, for: favorite.barcode, api: api, context: modelContext)
            }
        }
        .alert(
            "הפעולה נכשלה",
            isPresented: Binding(
                get: { model.actionError != nil },
                set: { if !$0 { model.actionError = nil } }
            )
        ) {
            Button("אישור", role: .cancel) { model.actionError = nil }
        } message: {
            Text(model.actionError ?? "")
        }
    }

    @ViewBuilder
    private var content: some View {
        if model.favorites.isEmpty {
            if !model.hasLoadedOnce {
                LoadingView(style: .list(rows: 5))
            } else if let error = model.loadError {
                ErrorStateView(error: error) {
                    await reload()
                }
            } else {
                EmptyStateView(
                    systemImage: "heart",
                    title: "עדיין אין מועדפים",
                    message: "סמנו מוצר בלב במסך המוצר, קבעו מחיר יעד ונראה לכם כאן מתי הוא יורד.",
                    actionTitle: "לחיפוש מוצרים"
                ) {
                    navigation.selectedTab = .search
                }
            }
        } else {
            favoritesList
        }
    }

    private var favoritesList: some View {
        List {
            if let cachedAt = model.cachedAt {
                Section {
                    Label {
                        Text("אין חיבור לשרת. מוצג מידע שמור, " + DateFormatting.updated(cachedAt) + ".")
                    } icon: {
                        Image(systemName: "wifi.slash")
                    }
                    .font(Theme.Typography.footnote)
                    .foregroundStyle(Theme.Colors.muted)
                    .listRowBackground(Theme.Colors.paper)
                }
            }

            Section {
                ForEach(model.favorites) { favorite in
                    NavigationLink(value: FavoritesProductRoute(barcode: favorite.barcode)) {
                        FavoriteRow(favorite: favorite)
                    }
                    .listRowBackground(Theme.Colors.paper)
                    .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                        Button(role: .destructive) {
                            remove(favorite)
                        } label: {
                            Label("הסרה", systemImage: "trash")
                        }
                        Button {
                            editing = favorite
                        } label: {
                            Label("מחיר יעד", systemImage: "target")
                        }
                        .tint(Theme.Colors.success)
                    }
                    .contextMenu {
                        Button {
                            editing = favorite
                        } label: {
                            Label(favorite.targetPrice == nil ? "קביעת מחיר יעד" : "עריכת מחיר היעד", systemImage: "target")
                        }
                        Button(role: .destructive) {
                            remove(favorite)
                        } label: {
                            Label("הסרה מהמועדפים", systemImage: "heart.slash")
                        }
                    }
                }
            } header: {
                Text(summaryText)
            } footer: {
                Text("החליקו על שורה כדי לקבוע מחיר יעד או להסיר אותה. משיכה למטה מרעננת את המחירים.")
            }
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
        .background(Theme.Colors.panel.ignoresSafeArea())
    }

    private var summaryText: String {
        let below = model.belowTargetCount
        if below == 1 { return "מוצר אחד מתחת למחיר היעד" }
        if below > 1 { return "\(below) מוצרים מתחת למחיר היעד" }
        let total = model.favorites.count
        return total == 1 ? "מוצר אחד במעקב" : "\(total) מוצרים במעקב"
    }

    /// Loads the favorites priced in the user's current location filter (GPS fix or city),
    /// so `current_min_price` and the below-target badge match what the user can buy.
    private func reload() async {
        let coordinate: Coordinate?
        if settings.locationMode == .gps {
            coordinate = await location.currentLocationIfAvailable()
        } else {
            coordinate = nil
        }
        model.location = settings.locationQuery(currentLocation: coordinate)
        await model.load(api: api, context: modelContext)
    }

    private func remove(_ favorite: Favorite) {
        Task { await model.remove(favorite, api: api, context: modelContext) }
    }
}

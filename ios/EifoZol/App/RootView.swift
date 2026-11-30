import SwiftData
import SwiftUI

/// The five top-level tabs (contracts §6). In RTL the first tab sits on the right.
enum AppTab: String, Hashable, CaseIterable, Sendable {
    case search
    case scan
    case lists
    case favorites
    case settings

    var title: String {
        switch self {
        case .search: return "חיפוש"
        case .scan: return "סריקה"
        case .lists: return "רשימה"
        case .favorites: return "מועדפים"
        case .settings: return "הגדרות"
        }
    }

    var systemImage: String {
        switch self {
        case .search: return "magnifyingglass"
        case .scan: return "barcode.viewfinder"
        case .lists: return "list.bullet"
        case .favorites: return "heart"
        case .settings: return "gearshape"
        }
    }
}

/// Cross-tab navigation state. Read with `@Environment(AppNavigation.self) private var navigation`
/// and switch tabs with `navigation.selectedTab = .lists`.
@MainActor
@Observable
final class AppNavigation {
    var selectedTab: AppTab = .search
}

struct RootView: View {
    @Environment(AppNavigation.self) private var navigation

    /// Favorites whose current minimum price is at or below the target (in-app "alert" badge).
    @Query(filter: #Predicate<CachedFavorite> { $0.belowTarget == true })
    private var belowTargetFavorites: [CachedFavorite]

    var body: some View {
        @Bindable var navigation = navigation
        TabView(selection: $navigation.selectedTab) {
            SearchTab()
                .tabItem { Label(AppTab.search.title, systemImage: AppTab.search.systemImage) }
                .tag(AppTab.search)

            ScanTab()
                .tabItem { Label(AppTab.scan.title, systemImage: AppTab.scan.systemImage) }
                .tag(AppTab.scan)

            ListsTab()
                .tabItem { Label(AppTab.lists.title, systemImage: AppTab.lists.systemImage) }
                .tag(AppTab.lists)

            FavoritesTab()
                .tabItem { Label(AppTab.favorites.title, systemImage: AppTab.favorites.systemImage) }
                .tag(AppTab.favorites)
                .badge(belowTargetFavorites.count)

            SettingsTab()
                .tabItem { Label(AppTab.settings.title, systemImage: AppTab.settings.systemImage) }
                .tag(AppTab.settings)
        }
        .tint(Theme.Colors.tint)
    }
}

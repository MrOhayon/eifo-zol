import SwiftUI

/// Searchable city list backed by `GET /v1/cities?q=` (only cities that have stores).
/// Used by the settings screen and by onboarding; push it inside a NavigationStack.
struct CitySearchView: View {
    /// CBS code of the current choice (shows a checkmark).
    let selectedCode: Int?
    /// Pops the screen after a choice. Onboarding passes false and navigates itself.
    let dismissOnSelect: Bool
    let onSelect: (City) -> Void

    @Environment(\.apiClient) private var api
    @Environment(\.dismiss) private var dismiss

    @State private var query = ""
    @State private var cities: [City] = []
    @State private var isLoading = false
    @State private var hasLoaded = false
    @State private var loadError: APIError?
    @State private var reloadToken = 0

    private static let resultLimit = 50

    init(selectedCode: Int?, dismissOnSelect: Bool = true, onSelect: @escaping (City) -> Void) {
        self.selectedCode = selectedCode
        self.dismissOnSelect = dismissOnSelect
        self.onSelect = onSelect
    }

    private struct SearchKey: Hashable {
        var query: String
        var token: Int
    }

    private var trimmedQuery: String {
        query.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    var body: some View {
        List {
            if let loadError, cities.isEmpty {
                Section {
                    VStack(alignment: .leading, spacing: Theme.Spacing.s) {
                        Label(loadError.userMessage, systemImage: "exclamationmark.triangle")
                            .foregroundStyle(Theme.Colors.ink)
                        Button("נסו שוב") { reloadToken += 1 }
                            .buttonStyle(.themeSecondaryCompact)
                    }
                    .padding(.vertical, Theme.Spacing.xs)
                    .listRowBackground(Theme.Colors.paper)
                }
            } else if hasLoaded, cities.isEmpty, !isLoading {
                Section {
                    ContentUnavailableView(
                        "לא נמצאה עיר",
                        systemImage: "mappin.slash",
                        description: Text("נסו לכתוב חלק מהשם, למשל ״ירו״ לירושלים. מוצגות רק ערים שיש בהן סניפים.")
                    )
                    .listRowBackground(Color.clear)
                }
            } else {
                Section {
                    ForEach(cities) { city in
                        Button {
                            onSelect(city)
                            if dismissOnSelect { dismiss() }
                        } label: {
                            CityRow(city: city, isSelected: city.code == selectedCode)
                        }
                        .listRowBackground(Theme.Colors.paper)
                    }
                } header: {
                    if !cities.isEmpty {
                        Text(trimmedQuery.isEmpty ? "ערים עם סניפים" : "תוצאות")
                    }
                } footer: {
                    if isLoading && cities.isEmpty {
                        HStack(spacing: Theme.Spacing.s) {
                            ProgressView()
                            Text("טוען ערים…")
                        }
                    }
                }
            }
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
        .background(Theme.Colors.panel.ignoresSafeArea())
        .navigationTitle("בחירת עיר")
        .navigationBarTitleDisplayMode(.inline)
        .searchable(
            text: $query,
            placement: .navigationBarDrawer(displayMode: .always),
            prompt: "חיפוש עיר או יישוב"
        )
        .autocorrectionDisabled()
        .task(id: SearchKey(query: trimmedQuery, token: reloadToken)) {
            await search()
        }
    }

    private func search() async {
        let text = trimmedQuery
        if hasLoaded {
            // Debounce typing; the first load runs at once.
            try? await Task.sleep(for: .milliseconds(300))
            guard !Task.isCancelled else { return }
        }
        isLoading = true
        do {
            let result = try await api.cities(query: text.isEmpty ? nil : text, limit: Self.resultLimit)
            guard !Task.isCancelled else { return }
            cities = result
            loadError = nil
        } catch {
            let apiError = APIError.wrap(error)
            guard !apiError.isCancelled, !Task.isCancelled else { return }
            loadError = apiError
            cities = []
        }
        isLoading = false
        hasLoaded = true
    }
}

private struct CityRow: View {
    let city: City
    let isSelected: Bool

    private var storesText: String? {
        switch city.storeCount {
        case ..<1: return nil
        case 1: return "סניף אחד"
        default: return "\(city.storeCount) סניפים"
        }
    }

    var body: some View {
        HStack(spacing: Theme.Spacing.m) {
            VStack(alignment: .leading, spacing: Theme.Spacing.xxs) {
                Text(city.nameHe)
                    .font(Theme.Typography.body)
                    .foregroundStyle(Theme.Colors.ink)
                if let storesText {
                    Text(storesText)
                        .font(Theme.Typography.footnote)
                        .foregroundStyle(Theme.Colors.muted)
                }
            }
            Spacer(minLength: Theme.Spacing.s)
            if isSelected {
                Image(systemName: "checkmark")
                    .font(Theme.Typography.bodyEmphasis)
                    .foregroundStyle(Theme.Colors.tint)
                    .accessibilityHidden(true)
            }
        }
        .frame(minHeight: Theme.Metrics.minHitTarget)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(isSelected ? [.isSelected] : [])
    }
}

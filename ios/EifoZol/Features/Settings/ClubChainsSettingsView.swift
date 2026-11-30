import SwiftUI

/// Multi-select of the chains whose customer club the user belongs to (`GET /v1/chains`).
/// Club prices are always shown separately; the basket uses them only for these chains.
struct ClubChainsSettingsView: View {
    @Environment(AppSettings.self) private var settings
    @Environment(\.apiClient) private var api

    @State private var chains: [Chain] = []
    @State private var hasLoaded = false
    @State private var loadError: APIError?

    init() {}

    var body: some View {
        content
            .navigationTitle("מועדוני לקוחות")
            .navigationBarTitleDisplayMode(.inline)
            .task { await load() }
    }

    @ViewBuilder
    private var content: some View {
        if chains.isEmpty {
            if !hasLoaded {
                LoadingView(style: .list(rows: 6))
                    .themeScreenBackground()
            } else if let loadError {
                ErrorStateView(error: loadError) { await load() }
                    .themeScreenBackground()
            } else {
                EmptyStateView(
                    systemImage: "cart",
                    title: "אין עדיין רשתות",
                    message: "השרת עוד לא טען נתוני רשתות. נסו שוב מאוחר יותר."
                )
                .themeScreenBackground()
            }
        } else {
            chainList
        }
    }

    private var chainList: some View {
        List {
            Section {
                ForEach(chains) { chain in
                    Toggle(isOn: membershipBinding(for: chain)) {
                        HStack(spacing: Theme.Spacing.m) {
                            ChainBadge(chainId: chain.id, name: chain.nameHe, style: .monogram)
                            VStack(alignment: .leading, spacing: Theme.Spacing.xxs) {
                                Text(chain.nameHe.isEmpty ? chain.slug : chain.nameHe)
                                    .font(Theme.Typography.body)
                                    .foregroundStyle(Theme.Colors.ink)
                                if chain.storeCount > 0 {
                                    Text(chain.storeCount == 1 ? "סניף אחד" : "\(chain.storeCount) סניפים")
                                        .font(Theme.Typography.footnote)
                                        .foregroundStyle(Theme.Colors.muted)
                                }
                            }
                        }
                    }
                    .frame(minHeight: Theme.Metrics.minHitTarget)
                    .listRowBackground(Theme.Colors.paper)
                }
            } header: {
                Text("אני חבר/ה במועדון של")
            } footer: {
                Text("מחירי מועדון מוצגים תמיד בנפרד. בחישוב הסל הזול נשתמש בהם רק ברשתות שסימנתם.")
            }

            if !settings.clubChains.isEmpty {
                Section {
                    Button("ניקוי הבחירה", role: .destructive) {
                        settings.clubChains = []
                    }
                    .listRowBackground(Theme.Colors.paper)
                }
            }
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
        .background(Theme.Colors.panel.ignoresSafeArea())
        .refreshable { await load() }
    }

    private func membershipBinding(for chain: Chain) -> Binding<Bool> {
        Binding(
            get: { settings.isClubMember(of: chain.id) },
            set: { settings.setClubMember($0, chainID: chain.id) }
        )
    }

    private func load() async {
        do {
            let result = try await api.chains()
            chains = result.sorted { lhs, rhs in
                lhs.nameHe.localizedStandardCompare(rhs.nameHe) == .orderedAscending
            }
            loadError = nil
            hasLoaded = true
            // Forget chains the server no longer lists, so they are not sent forever.
            if !result.isEmpty {
                let known = Set(result.map(\.id))
                let kept = settings.clubChains.intersection(known)
                if kept != settings.clubChains {
                    settings.clubChains = kept
                }
            }
        } catch {
            let apiError = APIError.wrap(error)
            guard !apiError.isCancelled else { return }
            loadError = apiError
            hasLoaded = true
        }
    }
}

/// Short Hebrew summary of the club selection for the settings row.
enum ClubChainsSummary {
    static func text(count: Int) -> String {
        switch count {
        case 0: return "ללא"
        case 1: return "רשת אחת"
        default: return "\(count) רשתות"
        }
    }
}

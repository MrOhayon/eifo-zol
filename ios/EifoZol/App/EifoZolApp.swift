import SwiftData
import SwiftUI

@main
struct EifoZolApp: App {
    @State private var settings: AppSettings
    @State private var locationService: LocationService
    @State private var navigation: AppNavigation
    private let modelContainer: ModelContainer
    private let api: APIClient

    init() {
        _settings = State(initialValue: AppSettings())
        _locationService = State(initialValue: LocationService())
        _navigation = State(initialValue: AppNavigation())
        modelContainer = CacheStore.makeContainer()
        api = APIClient.shared
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                // First-launch onboarding cover + app-wide PATCH /v1/me sync. Must sit inside
                // the environment chain below (it reads settings, location, API, modelContext).
                .onboardingGate()
                .environment(settings)
                .environment(locationService)
                .environment(navigation)
                .environment(\.apiClient, api)
                .environment(\.locale, AppLocale.hebrew)
                .environment(\.layoutDirection, .rightToLeft)
                .modelContainer(modelContainer)
                .task(id: settings.serverURLString) {
                    // Runs at launch and whenever the server URL changes in Settings.
                    let serverURL = settings.serverURL
                    await api.setBaseURL(serverURL)
                    // Anonymous device registration; failures are retried by the first authenticated call.
                    try? await api.authenticate()
                }
        }
    }
}

/// App-wide locale: Hebrew (Israel).
enum AppLocale {
    static let hebrew = Locale(identifier: "he_IL")
}

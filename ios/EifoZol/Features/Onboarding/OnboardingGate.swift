import SwiftData
import SwiftUI

/// Presents `OnboardingView` full screen until it has been completed once, and keeps the
/// server profile (`PATCH /v1/me`) in step with AppSettings for the whole app.
///
/// Apply it once at the app root, inside the environment it needs:
///
///     RootView()
///         .onboardingGate()
///         .environment(settings)
///         .environment(locationService)
///         ...
///
/// The cover content gets the root's environment re-injected explicitly (settings, location,
/// navigation, API client, SwiftData context, Hebrew locale, RTL), so nothing depends on how
/// a given iOS version propagates the environment into presented views.
struct OnboardingGate: ViewModifier {
    @AppStorage(OnboardingState.completedKey) private var completed = false

    @Environment(AppSettings.self) private var settings
    @Environment(LocationService.self) private var location
    @Environment(AppNavigation.self) private var navigation
    @Environment(\.apiClient) private var api
    @Environment(\.modelContext) private var modelContext
    @Environment(\.locale) private var locale
    @Environment(\.layoutDirection) private var layoutDirection

    /// Delay of the launch-time profile sync, so device registration runs first.
    private static let launchSyncDelay: Duration = .seconds(2)

    init() {}

    func body(content: Content) -> some View {
        content
            .fullScreenCover(isPresented: isPresented) {
                OnboardingView {
                    completed = true
                }
                .environment(settings)
                .environment(location)
                .environment(navigation)
                .environment(\.apiClient, api)
                .environment(\.modelContext, modelContext)
                .environment(\.locale, locale)
                .environment(\.layoutDirection, layoutDirection)
            }
            .onChange(of: profileKey, initial: true) { oldKey, newKey in
                // Not during onboarding: it syncs once when it finishes.
                guard completed else { return }
                let delay: Duration = oldKey == newKey ? Self.launchSyncDelay : .milliseconds(800)
                ProfileSyncer.shared.schedule(newKey.update, server: settings.serverURL, api: api, delay: delay)
            }
    }

    private var isPresented: Binding<Bool> {
        Binding(
            get: { !completed },
            set: { presented in
                if !presented { completed = true }
            }
        )
    }

    private var profileKey: ProfileSyncer.Key {
        ProfileSyncer.Key(server: settings.serverURLString, update: settings.profileUpdate)
    }
}

extension View {
    /// First-launch onboarding cover plus app-wide profile sync. See `OnboardingGate`.
    func onboardingGate() -> some View {
        modifier(OnboardingGate())
    }
}

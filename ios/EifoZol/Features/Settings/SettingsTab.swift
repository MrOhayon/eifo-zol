import CoreLocation
import SwiftUI
import UIKit

/// "הגדרות" tab: location (GPS or city), radius, channels, club chains, server URL and about.
/// Every change is saved locally by AppSettings and mirrored to `PATCH /v1/me`.
struct SettingsTab: View {
    @Environment(AppSettings.self) private var settings
    @Environment(LocationService.self) private var location
    @Environment(\.apiClient) private var api
    @Environment(\.openURL) private var openURL

    @AppStorage(OnboardingState.completedKey) private var onboardingCompleted = false

    @State private var syncer = ProfileSyncer.shared

    init() {}

    var body: some View {
        @Bindable var settings = settings
        NavigationStack {
            Form {
                locationSection(mode: $settings.locationMode)
                radiusSection(radius: $settings.radiusKm)
                channelsSection
                clubSection
                serverSection
                aboutSection
            }
            .scrollContentBackground(.hidden)
            .background(Theme.Colors.panel.ignoresSafeArea())
            .navigationTitle(AppTab.settings.title)
        }
        .onChange(of: syncKey, initial: true) { _, key in
            syncer.schedule(key.update, server: settings.serverURL, api: api)
        }
    }

    /// Everything that is mirrored to the server; a change schedules a sync.
    private var syncKey: ProfileSyncer.Key {
        ProfileSyncer.Key(server: settings.serverURLString, update: settings.profileUpdate)
    }

    // MARK: - Location

    private func locationSection(mode: Binding<LocationMode>) -> some View {
        Section {
            Picker("מקור המיקום", selection: mode) {
                ForEach(LocationMode.allCases) { option in
                    Text(option.title).tag(option)
                }
            }
            .pickerStyle(.inline)
            .labelsHidden()
            .listRowBackground(Theme.Colors.paper)

            if settings.locationMode == .gps {
                locationPermissionRow
                    .listRowBackground(Theme.Colors.paper)
            }

            NavigationLink {
                CitySearchView(selectedCode: settings.cityCode) { city in
                    settings.selectCity(city)
                }
            } label: {
                LabeledContent {
                    Text(settings.cityName ?? "לא נבחרה")
                        .foregroundStyle(settings.cityName == nil && settings.locationMode == .city ? Theme.Colors.sale : Theme.Colors.muted)
                } label: {
                    Text(settings.locationMode == .gps ? "עיר גיבוי" : "עיר")
                }
            }
            .listRowBackground(Theme.Colors.paper)

            if settings.cityName != nil {
                Button("ניקוי העיר", role: .destructive) {
                    settings.clearCity()
                }
                .listRowBackground(Theme.Colors.paper)
            }
        } header: {
            Text("מיקום")
        } footer: {
            Text(locationFooter)
        }
    }

    private var locationFooter: String {
        switch settings.locationMode {
        case .gps:
            return "המחירים והסל הזול יחושבו לפי המקום שבו אתם נמצאים. כשאין מיקום נשתמש בעיר הגיבוי, ואם לא נבחרה עיר נציג את כל הסניפים. לרוב הסניפים ידועה רק העיר, ולכן המרחקים משוערים."
        case .city:
            if settings.cityName == nil {
                return "בחרו עיר כדי לראות מחירים בסניפים הקרובים אליה. עד אז נציג את כל הסניפים."
            }
            return "המרחק לסניפים נמדד ממרכז העיר שבחרתם. לרוב הסניפים ידועה רק העיר, ולכן המרחקים משוערים."
        }
    }

    @ViewBuilder
    private var locationPermissionRow: some View {
        switch location.authorizationStatus {
        case .authorizedWhenInUse, .authorizedAlways:
            Label("יש הרשאה למיקום", systemImage: "location.fill")
                .foregroundStyle(Theme.Colors.success)
        case .notDetermined:
            Button {
                Task { await location.requestAuthorization() }
            } label: {
                Label("אישור גישה למיקום", systemImage: "location")
            }
        case .denied, .restricted:
            VStack(alignment: .leading, spacing: Theme.Spacing.s) {
                Label("אין הרשאה למיקום", systemImage: "location.slash")
                    .foregroundStyle(Theme.Colors.sale)
                Text("אפשר לאשר בהגדרות המכשיר, או לבחור עיר.")
                    .font(Theme.Typography.footnote)
                    .foregroundStyle(Theme.Colors.muted)
                Button("פתיחת הגדרות המכשיר") {
                    if let url = URL(string: UIApplication.openSettingsURLString) {
                        openURL(url)
                    }
                }
                .buttonStyle(.themeSecondaryCompact)
            }
            .padding(.vertical, Theme.Spacing.xs)
        @unknown default:
            Label("מצב הרשאת המיקום אינו ידוע", systemImage: "questionmark.circle")
                .foregroundStyle(Theme.Colors.muted)
        }
    }

    // MARK: - Radius

    private func radiusSection(radius: Binding<Double>) -> some View {
        Section {
            VStack(alignment: .leading, spacing: Theme.Spacing.s) {
                HStack {
                    Text("חיפוש סניפים במרחק של עד")
                        .foregroundStyle(Theme.Colors.ink)
                    Spacer(minLength: Theme.Spacing.s)
                    Text(DistanceFormatter.radius(settings.radiusKm))
                        .font(Theme.Typography.bodyEmphasis)
                        .monospacedDigit()
                        .foregroundStyle(Theme.Colors.ink)
                }
                .accessibilityHidden(true)

                Slider(value: radius, in: AppSettings.radiusRange, step: 1) {
                    Text("רדיוס חיפוש")
                } minimumValueLabel: {
                    Text(DistanceFormatter.radius(AppSettings.radiusRange.lowerBound))
                        .font(Theme.Typography.caption)
                        .foregroundStyle(Theme.Colors.muted)
                } maximumValueLabel: {
                    Text(DistanceFormatter.radius(AppSettings.radiusRange.upperBound))
                        .font(Theme.Typography.caption)
                        .foregroundStyle(Theme.Colors.muted)
                }
                .accessibilityValue(DistanceFormatter.radius(settings.radiusKm))
            }
            .padding(.vertical, Theme.Spacing.xs)
            .listRowBackground(Theme.Colors.paper)
        } header: {
            Text("רדיוס")
        } footer: {
            Text("חנויות אונליין נכללות תמיד, בלי קשר לרדיוס.")
        }
    }

    // MARK: - Channels

    private var channelsSection: some View {
        Section {
            ForEach(StoreChannel.allCases) { channel in
                Toggle(isOn: channelBinding(channel)) {
                    Label(channel.title, systemImage: channelSymbol(channel))
                }
                // The last enabled channel cannot be turned off.
                .disabled(settings.channels == [channel])
                .listRowBackground(Theme.Colors.paper)
            }
        } header: {
            Text("איפה קונים")
        } footer: {
            Text("״בסניף״ הם סניפים פיזיים, ״באתר״ הם אתרי הקנייה של הרשתות. צריך לבחור לפחות אחד.")
        }
    }

    private func channelBinding(_ channel: StoreChannel) -> Binding<Bool> {
        Binding(
            get: { settings.channels.contains(channel) },
            set: { settings.setChannel(channel, enabled: $0) }
        )
    }

    private func channelSymbol(_ channel: StoreChannel) -> String {
        switch channel {
        case .store: return "storefront"
        case .online: return "shippingbox"
        }
    }

    // MARK: - Clubs

    private var clubSection: some View {
        Section {
            NavigationLink {
                ClubChainsSettingsView()
            } label: {
                LabeledContent("מועדוני לקוחות") {
                    Text(ClubChainsSummary.text(count: settings.clubChains.count))
                        .foregroundStyle(Theme.Colors.muted)
                }
            }
            .listRowBackground(Theme.Colors.paper)
        } header: {
            Text("מחירי מועדון")
        } footer: {
            Text("סמנו את הרשתות שאתם חברים במועדון שלהן, כדי שהסל הזול יחשב גם את מחירי המועדון שלהן.")
        }
    }

    // MARK: - Server

    private var serverSection: some View {
        Section {
            NavigationLink {
                ServerSettingsView()
            } label: {
                LabeledContent("שרת") {
                    Text(serverHost)
                        .environment(\.layoutDirection, .leftToRight)
                        .foregroundStyle(Theme.Colors.muted)
                        .lineLimit(1)
                        .truncationMode(.middle)
                }
            }
            .listRowBackground(Theme.Colors.paper)

            HStack(alignment: .firstTextBaseline, spacing: Theme.Spacing.s) {
                Image(systemName: syncSymbol)
                    .foregroundStyle(syncer.isFailed ? Theme.Colors.sale : Theme.Colors.muted)
                    .accessibilityHidden(true)
                Text(syncer.statusText)
                    .font(Theme.Typography.footnote)
                    .foregroundStyle(Theme.Colors.muted)
                    .frame(maxWidth: .infinity, alignment: .leading)
                if syncer.isFailed {
                    Button("נסו שוב") {
                        syncer.syncNow(settings.profileUpdate, server: settings.serverURL, api: api)
                    }
                    .font(Theme.Typography.footnote)
                }
            }
            .listRowBackground(Theme.Colors.paper)
        } header: {
            Text("חיבור")
        }
    }

    private var serverHost: String {
        let url = settings.serverURL
        guard let host = url.host() else { return settings.serverURLString }
        if let port = url.port {
            return "\(host):\(port)"
        }
        return host
    }

    private var syncSymbol: String {
        switch syncer.status {
        case .idle: return "icloud"
        case .pending, .syncing: return "arrow.triangle.2.circlepath"
        case .synced: return "checkmark.icloud"
        case .failed: return "exclamationmark.icloud"
        }
    }

    // MARK: - About

    private var aboutSection: some View {
        Section {
            LabeledContent("גרסה") {
                Text(appVersion)
                    .environment(\.layoutDirection, .leftToRight)
                    .foregroundStyle(Theme.Colors.muted)
            }
            .listRowBackground(Theme.Colors.paper)

            VStack(alignment: .leading, spacing: Theme.Spacing.s) {
                Text("מקור הנתונים")
                    .font(Theme.Typography.bodyEmphasis)
                    .foregroundStyle(Theme.Colors.ink)
                Text("המחירים והמבצעים נלקחים מהקבצים שרשתות השיווק מחויבות לפרסם לציבור לפי חוק שקיפות מחירים (חוק קידום התחרות בענף המזון, התשע״ד–2014). הנתונים מתעדכנים כמה פעמים ביום.")
                    .font(Theme.Typography.footnote)
                    .foregroundStyle(Theme.Colors.muted)
                Text("המחירים מוצגים כפי שהרשתות פרסמו אותם. המחיר בקופה עשוי להיות שונה, למשל בגלל עדכון שעוד לא פורסם או מבצע מקומי.")
                    .font(Theme.Typography.footnote)
                    .foregroundStyle(Theme.Colors.muted)
            }
            .padding(.vertical, Theme.Spacing.xs)
            .listRowBackground(Theme.Colors.paper)

            Button {
                onboardingCompleted = false
            } label: {
                Label("הצגת מסך הפתיחה שוב", systemImage: "sparkles")
            }
            .listRowBackground(Theme.Colors.paper)
        } header: {
            Text("אודות איפה זול?")
        }
    }

    private var appVersion: String {
        let info = Bundle.main.infoDictionary
        let version = info?["CFBundleShortVersionString"] as? String ?? "—"
        let build = info?["CFBundleVersion"] as? String
        if let build, !build.isEmpty {
            return "\(version) (\(build))"
        }
        return version
    }
}

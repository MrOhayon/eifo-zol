import CoreLocation
import SwiftUI
import UIKit

/// Persisted onboarding flag (UserDefaults, read with `@AppStorage(OnboardingState.completedKey)`).
enum OnboardingState {
    static let completedKey = "onboarding.completed"

    static var isCompleted: Bool {
        UserDefaults.standard.bool(forKey: completedKey)
    }
}

/// First-launch flow: welcome → location (GPS permission or a city) → done.
/// Present it full screen with `.onboardingGate()` (see OnboardingGate.swift); `onFinish`
/// is called when the user completes or skips it.
struct OnboardingView: View {
    let onFinish: () -> Void

    @Environment(AppSettings.self) private var settings
    @Environment(LocationService.self) private var location
    @Environment(\.apiClient) private var api

    @State private var path: [OnboardingStep] = []

    init(onFinish: @escaping () -> Void) {
        self.onFinish = onFinish
    }

    var body: some View {
        NavigationStack(path: $path) {
            OnboardingWelcomePage(
                onStart: { path.append(.location) },
                onSkip: finish
            )
            .navigationDestination(for: OnboardingStep.self) { step in
                switch step {
                case .location:
                    OnboardingLocationPage(
                        onUseGPS: { path.append(.done) },
                        onChooseCity: { path.append(.city) },
                        onSkip: finish
                    )
                case .city:
                    CitySearchView(selectedCode: settings.cityCode, dismissOnSelect: false) { city in
                        settings.selectCity(city)
                        settings.locationMode = .city
                        path.append(.done)
                    }
                case .done:
                    OnboardingDonePage(onFinish: finish)
                }
            }
        }
        .tint(Theme.Colors.tint)
    }

    private func finish() {
        ProfileSyncer.shared.schedule(settings.profileUpdate, server: settings.serverURL, api: api, delay: .zero)
        onFinish()
    }
}

/// Pages pushed inside the onboarding NavigationStack.
enum OnboardingStep: Hashable {
    case location
    case city
    case done
}

// MARK: - Welcome

private struct OnboardingWelcomePage: View {
    let onStart: () -> Void
    let onSkip: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                    OnboardingHeroMark(systemImage: "tag.fill")
                        .padding(.top, Theme.Spacing.xxl)

                    VStack(alignment: .leading, spacing: Theme.Spacing.s) {
                        Text("איפה זול?")
                            .font(Theme.Typography.display)
                            .foregroundStyle(Theme.Colors.ink)
                            .accessibilityAddTraits(.isHeader)
                        Text("משווים מחירים בין רשתות הסופרמרקטים, לפי המקום שלכם.")
                            .font(Theme.Typography.title2)
                            .foregroundStyle(Theme.Colors.ink)
                    }

                    VStack(alignment: .leading, spacing: Theme.Spacing.l) {
                        OnboardingFeatureRow(
                            systemImage: "magnifyingglass",
                            title: "חיפוש וסריקה",
                            message: "מחפשים מוצר או סורקים ברקוד ורואים כמה הוא עולה בכל סניף."
                        )
                        OnboardingFeatureRow(
                            systemImage: "cart",
                            title: "הסל הזול",
                            message: "בונים רשימת קניות ומגלים באיזה סניף היא יוצאת הכי זולה."
                        )
                        OnboardingFeatureRow(
                            systemImage: "heart",
                            title: "מחיר יעד",
                            message: "שומרים מוצרים במועדפים ורואים מתי המחיר יורד אל היעד שקבעתם."
                        )
                    }
                }
                .padding(.horizontal, Theme.Spacing.screen)
                .padding(.bottom, Theme.Spacing.xl)
                .frame(maxWidth: .infinity, alignment: .leading)
            }

            OnboardingFooter {
                Button("בואו נתחיל", action: onStart)
                    .buttonStyle(.themePrimary)
            }
        }
        .themeScreenBackground()
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button("דילוג", action: onSkip)
            }
        }
        .navigationBarTitleDisplayMode(.inline)
    }
}

// MARK: - Location

private struct OnboardingLocationPage: View {
    let onUseGPS: () -> Void
    let onChooseCity: () -> Void
    let onSkip: () -> Void

    @Environment(AppSettings.self) private var settings
    @Environment(LocationService.self) private var location
    @Environment(\.openURL) private var openURL

    @State private var isRequesting = false
    @State private var deniedMessage: String?

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                    OnboardingHeroMark(systemImage: "location.fill")
                        .padding(.top, Theme.Spacing.xl)

                    VStack(alignment: .leading, spacing: Theme.Spacing.s) {
                        Text("איפה אתם קונים?")
                            .font(Theme.Typography.title)
                            .foregroundStyle(Theme.Colors.ink)
                            .accessibilityAddTraits(.isHeader)
                        Text("כדי להציג מחירים בסניפים הקרובים אליכם צריך לדעת את האזור. המיקום משמש רק לחישוב המרחק לסניפים.")
                            .font(Theme.Typography.body)
                            .foregroundStyle(Theme.Colors.muted)
                    }

                    if let deniedMessage {
                        VStack(alignment: .leading, spacing: Theme.Spacing.s) {
                            Label(deniedMessage, systemImage: "location.slash")
                                .font(Theme.Typography.callout)
                                .foregroundStyle(Theme.Colors.ink)
                            Button("פתיחת הגדרות המכשיר") {
                                if let url = URL(string: UIApplication.openSettingsURLString) {
                                    openURL(url)
                                }
                            }
                            .buttonStyle(.themeSecondaryCompact)
                        }
                        .themeCard(padding: Theme.Spacing.m)
                    }
                }
                .padding(.horizontal, Theme.Spacing.screen)
                .padding(.bottom, Theme.Spacing.xl)
                .frame(maxWidth: .infinity, alignment: .leading)
            }

            OnboardingFooter {
                Button(action: useGPS) {
                    ButtonLabel(title: "להשתמש במיקום שלי", systemImage: "location.fill", isLoading: isRequesting)
                }
                .buttonStyle(.themePrimary)
                .disabled(isRequesting)

                Button(action: onChooseCity) {
                    ButtonLabel(title: "לבחור עיר", systemImage: "building.2")
                }
                .buttonStyle(.themeSecondary)
                .disabled(isRequesting)
            }
        }
        .themeScreenBackground()
        .navigationTitle("מיקום")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button("דילוג", action: onSkip)
                    .disabled(isRequesting)
            }
        }
    }

    private func useGPS() {
        guard !isRequesting else { return }
        isRequesting = true
        deniedMessage = nil
        Task {
            let status = await location.requestAuthorization()
            isRequesting = false
            switch status {
            case .authorizedWhenInUse, .authorizedAlways:
                settings.locationMode = .gps
                onUseGPS()
            case .denied:
                deniedMessage = "לא ניתנה הרשאה למיקום. אפשר לאשר אותה בהגדרות המכשיר, או פשוט לבחור עיר."
            case .restricted:
                deniedMessage = "הגישה למיקום מוגבלת במכשיר הזה. בחרו עיר במקום."
            case .notDetermined:
                deniedMessage = "לא התקבלה תשובה לבקשת המיקום. נסו שוב או בחרו עיר."
            @unknown default:
                deniedMessage = "לא הצלחנו לבדוק את הרשאת המיקום. בחרו עיר במקום."
            }
        }
    }
}

// MARK: - Done

private struct OnboardingDonePage: View {
    let onFinish: () -> Void

    @Environment(AppSettings.self) private var settings

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                    OnboardingHeroMark(systemImage: "checkmark")
                        .padding(.top, Theme.Spacing.xl)

                    VStack(alignment: .leading, spacing: Theme.Spacing.s) {
                        Text("הכול מוכן")
                            .font(Theme.Typography.title)
                            .foregroundStyle(Theme.Colors.ink)
                            .accessibilityAddTraits(.isHeader)
                        Text("נחפש עבורכם את המחירים הזולים באזור שבחרתם.")
                            .font(Theme.Typography.body)
                            .foregroundStyle(Theme.Colors.muted)
                    }

                    VStack(alignment: .leading, spacing: Theme.Spacing.s) {
                        Text("האזור שלכם")
                            .font(Theme.Typography.captionEmphasis)
                            .foregroundStyle(Theme.Colors.muted)
                        Label(settings.locationSummary, systemImage: settings.locationMode == .gps ? "location.fill" : "building.2")
                            .font(Theme.Typography.headline)
                            .foregroundStyle(Theme.Colors.ink)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .themeCard(padding: Theme.Spacing.l)

                    Text("את הרדיוס, ערוצי הקנייה (בסניף / באתר) ומועדוני הלקוחות שלכם אפשר לשנות בכל רגע בלשונית ״הגדרות״.")
                        .font(Theme.Typography.footnote)
                        .foregroundStyle(Theme.Colors.muted)
                }
                .padding(.horizontal, Theme.Spacing.screen)
                .padding(.bottom, Theme.Spacing.xl)
                .frame(maxWidth: .infinity, alignment: .leading)
            }

            OnboardingFooter {
                Button("להתחיל לחסוך", action: onFinish)
                    .buttonStyle(.themePrimary)
            }
        }
        .themeScreenBackground()
        .navigationBarTitleDisplayMode(.inline)
    }
}

// MARK: - Shared pieces

/// Large shelf-tag yellow badge with a symbol, used at the top of every page.
private struct OnboardingHeroMark: View {
    let systemImage: String

    @ScaledMetric(relativeTo: .largeTitle) private var size: CGFloat = 72

    var body: some View {
        RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
            .fill(Theme.Colors.tag)
            .overlay(
                RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                    .strokeBorder(Theme.Colors.tagEdge, lineWidth: Theme.Metrics.hairline)
            )
            .overlay(
                Image(systemName: systemImage)
                    .font(.system(size: size * 0.42, weight: .bold))
                    .foregroundStyle(Theme.Colors.tagInk)
            )
            .frame(width: size, height: size)
            .accessibilityHidden(true)
    }
}

private struct OnboardingFeatureRow: View {
    let systemImage: String
    let title: String
    let message: String

    var body: some View {
        HStack(alignment: .top, spacing: Theme.Spacing.m) {
            Image(systemName: systemImage)
                .font(Theme.Typography.headline)
                .foregroundStyle(Theme.Colors.ink)
                .frame(width: 32, height: 32)
                .background(
                    RoundedRectangle(cornerRadius: Theme.Radius.chip, style: .continuous)
                        .fill(Theme.Colors.panel)
                )
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: Theme.Spacing.xxs) {
                Text(title)
                    .font(Theme.Typography.headline)
                    .foregroundStyle(Theme.Colors.ink)
                Text(message)
                    .font(Theme.Typography.subheadline)
                    .foregroundStyle(Theme.Colors.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

/// Bottom action area pinned under the scrolling content.
private struct OnboardingFooter<Content: View>: View {
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(spacing: Theme.Spacing.s) {
            content()
        }
        .padding(.horizontal, Theme.Spacing.screen)
        .padding(.top, Theme.Spacing.m)
        .padding(.bottom, Theme.Spacing.l)
        .background(
            Theme.Colors.background
                .shadow(color: Theme.Colors.rule.opacity(0.6), radius: 0, x: 0, y: -Theme.Metrics.hairline)
                .ignoresSafeArea(edges: .bottom)
        )
    }
}

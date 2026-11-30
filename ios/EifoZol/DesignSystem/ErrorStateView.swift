// ErrorStateView.swift — centered error with a Hebrew retry button.
//
// PUBLIC API
//   ErrorStateView(title: String = "משהו השתבש", message: String,
//                  retryTitle: String = "נסו שוב", retry: @escaping () async -> Void)
//   ErrorStateView(error: Error, retry: @escaping () async -> Void)
//     Title/icon derived from the error (APIError / URLError: offline, timeout, server
//     unreachable, ...); message = APIError.errorDescription (Hebrew) or a mapped text.
//   ErrorStateView.message(for: Error) -> String    Hebrew message for any error
//
//   Examples:
//     ErrorStateView(error: error) { await model.load() }
//     ErrorStateView(message: "לא הצלחנו לטעון את הרשימה") { model.reload() }
//
// The retry closure may be async: the button shows a spinner and is disabled until it
// returns. A synchronous closure works too (it converts to `() async -> Void`).

import SwiftUI

struct ErrorStateView: View {
    private let title: String
    private let message: String
    private let retryTitle: String
    private let systemImage: String
    private let retry: () async -> Void

    @State private var isRetrying = false

    init(
        title: String = "משהו השתבש",
        message: String,
        retryTitle: String = "נסו שוב",
        retry: @escaping () async -> Void
    ) {
        self.title = title
        self.message = message
        self.retryTitle = retryTitle
        self.systemImage = "exclamationmark.triangle"
        self.retry = retry
    }

    init(error: Error, retry: @escaping () async -> Void) {
        self.title = ErrorStateView.title(for: error)
        self.message = ErrorStateView.message(for: error)
        self.retryTitle = "נסו שוב"
        self.systemImage = ErrorStateView.systemImage(for: error)
        self.retry = retry
    }

    var body: some View {
        GeometryReader { proxy in
            ScrollView {
                content
                    .frame(maxWidth: .infinity, minHeight: proxy.size.height)
            }
            .scrollBounceBehavior(.basedOnSize)
        }
    }

    private var content: some View {
        VStack(spacing: Theme.Spacing.l) {
            StateIllustration(systemImage: systemImage, tone: .sale)

            VStack(spacing: Theme.Spacing.s) {
                Text(title)
                    .font(Theme.Typography.title2)
                    .foregroundStyle(Theme.Colors.ink)
                    .accessibilityAddTraits(.isHeader)
                Text(message)
                    .font(Theme.Typography.body)
                    .foregroundStyle(Theme.Colors.muted)
            }
            .multilineTextAlignment(.center)
            .frame(maxWidth: 420)

            Button {
                guard !isRetrying else { return }
                isRetrying = true
                Task {
                    await retry()
                    isRetrying = false
                }
            } label: {
                ButtonLabel(title: retryTitle, systemImage: "arrow.clockwise", isLoading: isRetrying)
            }
            .buttonStyle(.themePrimaryCompact)
            .disabled(isRetrying)
            .padding(.top, Theme.Spacing.xs)
        }
        .padding(.horizontal, Theme.Spacing.xl)
        .padding(.vertical, Theme.Spacing.xxl)
    }

    // MARK: Error mapping

    static func title(for error: Error) -> String {
        if let apiError = error as? APIError {
            switch apiError {
            case .offline: return "אין חיבור לאינטרנט"
            case .timeout: return "השרת לא ענה בזמן"
            case .cannotReachServer, .invalidServerURL: return "אין גישה לשרת"
            case .notFound: return "לא נמצא"
            default: return "משהו השתבש"
            }
        }
        if let urlError = error as? URLError {
            switch urlError.code {
            case .notConnectedToInternet, .networkConnectionLost, .dataNotAllowed:
                return "אין חיבור לאינטרנט"
            case .timedOut:
                return "השרת לא ענה בזמן"
            case .cannotFindHost, .cannotConnectToHost, .dnsLookupFailed:
                return "אין גישה לשרת"
            default:
                return "משהו השתבש"
            }
        }
        return "משהו השתבש"
    }

    static func message(for error: Error) -> String {
        if let urlError = error as? URLError {
            switch urlError.code {
            case .notConnectedToInternet, .networkConnectionLost, .dataNotAllowed:
                return "בדקו את החיבור לרשת ונסו שוב."
            case .timedOut:
                return "החיבור לשרת לקח יותר מדי זמן. נסו שוב בעוד רגע."
            case .cannotFindHost, .cannotConnectToHost, .dnsLookupFailed:
                return "לא הצלחנו להגיע לשרת. אפשר לבדוק את כתובת השרת בהגדרות."
            case .secureConnectionFailed, .serverCertificateUntrusted, .serverCertificateHasBadDate,
                 .serverCertificateNotYetValid, .serverCertificateHasUnknownRoot:
                return "החיבור המאובטח לשרת נכשל. בדקו את כתובת השרת בהגדרות."
            case .badServerResponse:
                return "השרת החזיר תשובה לא תקינה. נסו שוב בעוד רגע."
            default:
                return "לא הצלחנו לטעון את המידע. נסו שוב."
            }
        }
        if error is DecodingError {
            return "התקבל מהשרת מידע בפורמט לא צפוי. ייתכן שצריך לעדכן את האפליקציה."
        }
        if let localized = error as? LocalizedError,
           let description = localized.errorDescription,
           !description.isEmpty {
            return description
        }
        return "לא הצלחנו לטעון את המידע. נסו שוב."
    }

    private static func systemImage(for error: Error) -> String {
        if let apiError = error as? APIError {
            switch apiError {
            case .offline: return "wifi.slash"
            case .timeout: return "clock.badge.exclamationmark"
            case .notFound: return "magnifyingglass"
            default: return "exclamationmark.triangle"
            }
        }
        if let urlError = error as? URLError {
            switch urlError.code {
            case .notConnectedToInternet, .networkConnectionLost, .dataNotAllowed:
                return "wifi.slash"
            case .timedOut:
                return "clock.badge.exclamationmark"
            default:
                return "exclamationmark.triangle"
            }
        }
        return "exclamationmark.triangle"
    }
}

// MARK: - Preview

#Preview("Error, offline") {
    ErrorStateView(error: APIError.offline) {
        try? await Task.sleep(nanoseconds: 1_000_000_000)
    }
    .themeScreenBackground()
    .themeHebrewPreview()
}

#Preview("Error, custom") {
    ErrorStateView(message: "לא הצלחנו לטעון את הרשימה.") {}
        .themeScreenBackground()
        .themeHebrewPreview()
}

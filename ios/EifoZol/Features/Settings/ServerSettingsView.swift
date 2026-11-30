import SwiftUI

/// Server URL editor with a connection test (`GET /v1/health`).
/// The typed address is tested with a throwaway client before it is saved.
struct ServerSettingsView: View {
    @Environment(AppSettings.self) private var settings

    @State private var input = ""
    @State private var inputError: String?
    @State private var check: ServerCheckState = .idle
    @State private var checkTask: Task<Void, Never>?
    /// The address the current `check` result belongs to.
    @State private var checkedURL: URL?
    @FocusState private var isFieldFocused: Bool

    init() {}

    private var normalizedInput: URL? {
        APIClient.normalizedServerURL(from: input)
    }

    private var inputDiffersFromSaved: Bool {
        guard let normalizedInput else { return true }
        return normalizedInput.absoluteString != settings.serverURLString
    }

    var body: some View {
        Form {
            Section {
                TextField("https://api.example.com", text: $input)
                    .keyboardType(.URL)
                    .textContentType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .submitLabel(.done)
                    .focused($isFieldFocused)
                    .onSubmit(save)
                    .onChange(of: input) { _, newValue in
                        inputError = nil
                        // A result only describes the address it tested; editing to another one clears it.
                        guard APIClient.normalizedServerURL(from: newValue) != checkedURL else { return }
                        checkTask?.cancel()
                        checkedURL = nil
                        check = .idle
                    }
                    // URLs are left-to-right text.
                    .environment(\.layoutDirection, .leftToRight)
                    .multilineTextAlignment(.leading)
                    .listRowBackground(Theme.Colors.paper)

                if let inputError {
                    Label(inputError, systemImage: "exclamationmark.triangle")
                        .font(Theme.Typography.footnote)
                        .foregroundStyle(Theme.Colors.sale)
                        .listRowBackground(Theme.Colors.paper)
                }
            } header: {
                Text("כתובת השרת")
            } footer: {
                Text("לשרת במחשב הביתי אפשר לכתוב למשל 192.168.1.20:8000 (כתובות מקומיות מקבלות http). בפעם הראשונה iOS יבקש הרשאה לרשת המקומית.")
            }

            Section {
                Button(action: runCheck) {
                    ButtonLabel(title: "בדוק חיבור", systemImage: "antenna.radiowaves.left.and.right", isLoading: check == .checking)
                }
                .disabled(check == .checking || input.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                .listRowBackground(Theme.Colors.paper)

                ServerCheckResultView(state: check)
                    .listRowBackground(Theme.Colors.paper)
            }

            Section {
                Button(action: save) {
                    Label("שמירת הכתובת", systemImage: "checkmark.circle")
                }
                .disabled(!inputDiffersFromSaved)
                .listRowBackground(Theme.Colors.paper)

                if !settings.isUsingDefaultServer {
                    Button(role: .destructive) {
                        settings.resetServerURL()
                        input = settings.serverURLString
                        inputError = nil
                        runCheck()
                    } label: {
                        Label("חזרה לשרת ברירת המחדל", systemImage: "arrow.uturn.backward")
                    }
                    .listRowBackground(Theme.Colors.paper)
                }
            } footer: {
                VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                    Text("בשימוש כעת:")
                    Text(settings.serverURLString)
                        .environment(\.layoutDirection, .leftToRight)
                        .textSelection(.enabled)
                }
            }
        }
        .scrollContentBackground(.hidden)
        .background(Theme.Colors.panel.ignoresSafeArea())
        .navigationTitle("שרת")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear {
            if input.isEmpty {
                input = settings.serverURLString
            }
        }
        .onDisappear {
            checkTask?.cancel()
        }
    }

    private func save() {
        guard settings.applyServerURL(input) else {
            inputError = "הכתובת אינה תקינה. כתבו כתובת כמו https://example.com או 192.168.1.20:8000."
            return
        }
        input = settings.serverURLString
        inputError = nil
        isFieldFocused = false
        runCheck()
    }

    private func runCheck() {
        guard let url = normalizedInput else {
            inputError = "הכתובת אינה תקינה. כתבו כתובת כמו https://example.com או 192.168.1.20:8000."
            return
        }
        inputError = nil
        checkTask?.cancel()
        checkedURL = url
        check = .checking
        checkTask = Task {
            let state = await ServerCheckState.run(against: url)
            guard !Task.isCancelled else { return }
            check = state
        }
    }
}

/// Result of a `/v1/health` probe.
enum ServerCheckState: Equatable {
    case idle
    case checking
    case ok(HealthStatus)
    /// The server answered but reported a problem (e.g. 503, database down).
    case degraded(String)
    case failed(String)

    /// Probes `url` with a separate client, so the saved server and its token are untouched.
    static func run(against url: URL) async -> ServerCheckState {
        let client = APIClient(baseURL: url)
        do {
            let health = try await client.health()
            if health.isOK {
                return .ok(health)
            }
            return .degraded("השרת עונה, אבל מסד הנתונים אינו זמין כרגע.")
        } catch {
            let apiError = APIError.wrap(error)
            if apiError.isCancelled { return .idle }
            switch apiError {
            case .server(let status, _) where status == 503:
                return .degraded("השרת עונה, אבל מסד הנתונים אינו זמין כרגע.")
            case .notFound:
                return .failed("בכתובת הזו עונה שרת אחר, לא השרת של איפה זול?")
            case .decoding:
                return .failed("בכתובת הזו יש שרת, אבל התשובה שלו לא נראית כמו שרת של איפה זול?.")
            default:
                return .failed(apiError.userMessage)
            }
        }
    }
}

/// Inline display of a server check.
struct ServerCheckResultView: View {
    let state: ServerCheckState

    var body: some View {
        switch state {
        case .idle:
            Text("הבדיקה פונה ל־/v1/health בכתובת שבשדה, גם לפני שמירה.")
                .font(Theme.Typography.footnote)
                .foregroundStyle(Theme.Colors.muted)
        case .checking:
            HStack(spacing: Theme.Spacing.s) {
                ProgressView()
                Text("בודק חיבור…")
                    .font(Theme.Typography.subheadline)
                    .foregroundStyle(Theme.Colors.muted)
            }
        case .ok(let health):
            VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                Label("החיבור תקין", systemImage: "checkmark.circle.fill")
                    .font(Theme.Typography.bodyEmphasis)
                    .foregroundStyle(Theme.Colors.success)
                if let last = health.lastIngestAt {
                    Text("עדכון מחירים אחרון: " + DateFormatting.dayTime(last) + " (" + DateFormatting.relative(last) + ")")
                        .font(Theme.Typography.footnote)
                        .foregroundStyle(Theme.Colors.muted)
                } else {
                    Text("השרת עדיין לא קלט קובצי מחירים.")
                        .font(Theme.Typography.footnote)
                        .foregroundStyle(Theme.Colors.muted)
                }
            }
            .accessibilityElement(children: .combine)
        case .degraded(let message):
            Label(message, systemImage: "exclamationmark.triangle.fill")
                .font(Theme.Typography.subheadline)
                .foregroundStyle(Theme.Colors.ink)
        case .failed(let message):
            Label(message, systemImage: "xmark.octagon.fill")
                .font(Theme.Typography.subheadline)
                .foregroundStyle(Theme.Colors.sale)
        }
    }
}

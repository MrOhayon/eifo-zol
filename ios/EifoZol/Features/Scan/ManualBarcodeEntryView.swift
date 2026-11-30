import SwiftUI

/// Why the camera is not scanning, shown above the manual entry field.
struct ScanNotice: Equatable {
    var systemImage: String
    var title: String
    var message: String
    var actionTitle: String?
    var actionSystemImage: String?
}

/// Typed barcode lookup: the fallback when the camera cannot scan, and a sheet next to the
/// live scanner. Accepts digits only (number pad; pasted text is filtered) and calls `onSubmit`
/// with the code as printed under the bars, leading zeros kept.
struct ManualBarcodeEntryView: View {
    private let notice: ScanNotice?
    private let onNoticeAction: (() -> Void)?
    private let autoFocus: Bool
    private let onSubmit: (String) -> Void

    @State private var text = ""
    @State private var showsValidation = false
    @FocusState private var isFieldFocused: Bool

    /// - Parameters:
    ///   - notice: explanation card above the field (camera unavailable, permission, ...).
    ///   - onNoticeAction: runs when the notice's button is tapped (shown only with an action title).
    ///   - autoFocus: focus the field and open the number pad on appear.
    ///   - onSubmit: receives a valid digits-only barcode.
    init(
        notice: ScanNotice? = nil,
        onNoticeAction: (() -> Void)? = nil,
        autoFocus: Bool = false,
        onSubmit: @escaping (String) -> Void
    ) {
        self.notice = notice
        self.onNoticeAction = onNoticeAction
        self.autoFocus = autoFocus
        self.onSubmit = onSubmit
    }

    private var isValid: Bool { ScannedBarcode.isValidManual(text) }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                if let notice {
                    noticeCard(notice)
                }
                entryCard
            }
            .padding(.horizontal, Theme.Spacing.screen)
            .padding(.vertical, Theme.Spacing.l)
            .frame(maxWidth: 560)
            .frame(maxWidth: .infinity)
        }
        .scrollDismissesKeyboard(.interactively)
        .themeScreenBackground()
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("הצגת מחירים") { submit() }
                    .fontWeight(.semibold)
                    .disabled(!isValid)
            }
        }
        .onAppear {
            if autoFocus {
                isFieldFocused = true
            }
        }
    }

    // MARK: Sections

    private func noticeCard(_ notice: ScanNotice) -> some View {
        VStack(spacing: Theme.Spacing.m) {
            StateIllustration(systemImage: notice.systemImage, tone: .tag)
            Text(notice.title)
                .font(Theme.Typography.title2)
                .foregroundStyle(Theme.Colors.ink)
                .accessibilityAddTraits(.isHeader)
            Text(notice.message)
                .font(Theme.Typography.body)
                .foregroundStyle(Theme.Colors.muted)
                .fixedSize(horizontal: false, vertical: true)
            if let actionTitle = notice.actionTitle, let onNoticeAction {
                Button(action: onNoticeAction) {
                    ButtonLabel(title: actionTitle, systemImage: notice.actionSystemImage)
                }
                .buttonStyle(.themePrimaryCompact)
                .padding(.top, Theme.Spacing.xs)
            }
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: .infinity)
        .themeCard()
    }

    private var entryCard: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.m) {
            Text("הקלדת ברקוד")
                .font(Theme.Typography.headline)
                .foregroundStyle(Theme.Colors.ink)
                .accessibilityAddTraits(.isHeader)

            Text("המספר מופיע מתחת לפסי הברקוד שעל האריזה, בדרך כלל 13 ספרות.")
                .font(Theme.Typography.subheadline)
                .foregroundStyle(Theme.Colors.muted)
                .fixedSize(horizontal: false, vertical: true)

            TextField("7290000000000", text: $text)
                .keyboardType(.numberPad)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .font(Font.system(.title3, design: .monospaced, weight: .semibold))
                .foregroundStyle(Theme.Colors.ink)
                .focused($isFieldFocused)
                .submitLabel(.search)
                .onSubmit { submit() }
                // Barcode digits read left to right even in the Hebrew UI.
                .environment(\.layoutDirection, .leftToRight)
                .multilineTextAlignment(.leading)
                .padding(.horizontal, Theme.Spacing.m)
                .frame(minHeight: Theme.Metrics.minHitTarget + Theme.Spacing.s)
                .background(
                    RoundedRectangle(cornerRadius: Theme.Radius.button, style: .continuous)
                        .fill(Theme.Colors.background)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: Theme.Radius.button, style: .continuous)
                        .strokeBorder(
                            showsValidation && !isValid ? Theme.Colors.sale : Theme.Colors.rule,
                            lineWidth: isFieldFocused ? 2 : Theme.Metrics.hairline
                        )
                )
                .accessibilityLabel("מספר ברקוד")
                .onChange(of: text) { _, newValue in
                    let filtered = ScannedBarcode.digitsOnly(newValue)
                    if filtered != newValue {
                        text = filtered
                    }
                    if showsValidation, ScannedBarcode.isValidManual(filtered) {
                        showsValidation = false
                    }
                }

            if showsValidation && !isValid {
                Text(validationMessage)
                    .font(Theme.Typography.footnote)
                    .foregroundStyle(Theme.Colors.sale)
                    .fixedSize(horizontal: false, vertical: true)
            }

            Button {
                submit()
            } label: {
                ButtonLabel(title: "הצגת מחירים", systemImage: "magnifyingglass")
            }
            .buttonStyle(.themePrimary)
            .disabled(text.isEmpty)
            .padding(.top, Theme.Spacing.xs)
        }
        .themeCard()
    }

    private var validationMessage: String {
        let range = ScannedBarcode.manualLengthRange
        return "ברקוד צריך להכיל \(range.lowerBound) עד \(range.upperBound) ספרות. כרגע: \(text.count)."
    }

    // MARK: Actions

    private func submit() {
        let code = ScannedBarcode.digitsOnly(text)
        guard ScannedBarcode.isValidManual(code) else {
            showsValidation = true
            return
        }
        showsValidation = false
        isFieldFocused = false
        onSubmit(code)
        text = ""
    }
}

#Preview("Manual entry, unsupported device") {
    NavigationStack {
        ManualBarcodeEntryView(
            notice: ScanNotice(
                systemImage: "barcode.viewfinder",
                title: "אין סריקה במצלמה במכשיר הזה",
                message: "אפשר להקליד את מספר הברקוד ולקבל את כל המחירים.",
                actionTitle: nil,
                actionSystemImage: nil
            ),
            onSubmit: { _ in }
        )
        .navigationTitle("סריקה")
        .navigationBarTitleDisplayMode(.inline)
    }
    .themeHebrewPreview()
}

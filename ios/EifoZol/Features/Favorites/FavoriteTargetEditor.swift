import SwiftUI

/// Sheet for setting or clearing a favorite's target price (`PUT /v1/favorites/{barcode}`).
/// An empty field clears the target.
struct FavoriteTargetEditor: View {
    let favorite: Favorite
    let onSave: (Decimal?) async throws -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var text: String
    @State private var isSaving = false
    @State private var errorMessage: String?
    @FocusState private var isFieldFocused: Bool

    private static let maxTarget = Decimal(100_000)

    init(favorite: Favorite, onSave: @escaping (Decimal?) async throws -> Void) {
        self.favorite = favorite
        self.onSave = onSave
        _text = State(initialValue: favorite.targetPrice.map { DecimalCoding.string($0, scale: 2) } ?? "")
    }

    private var trimmedText: String {
        text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private var parsedTarget: Decimal? {
        PriceFormatter.parse(trimmedText)
    }

    private var isValid: Bool {
        if trimmedText.isEmpty { return true }
        guard let value = parsedTarget else { return false }
        return value > 0 && value < Self.maxTarget
    }

    /// 10% below the current minimum price, rounded down to 10 agorot.
    private var suggestedTarget: Decimal? {
        guard let current = favorite.currentMinPrice, current > 0 else { return nil }
        var reduced = current * Decimal(9) / Decimal(10)
        var rounded = Decimal()
        NSDecimalRound(&rounded, &reduced, 1, .down)
        return rounded > 0 ? rounded : nil
    }

    private var title: String {
        favorite.nameHe.isEmpty ? favorite.barcode : favorite.nameHe
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text(title)
                        .font(Theme.Typography.headline)
                        .foregroundStyle(Theme.Colors.ink)
                    LabeledContent("המחיר הנמוך כעת") {
                        Text(PriceFormatter.string(favorite.currentMinPrice))
                            .font(Theme.Typography.priceSmall)
                            .foregroundStyle(Theme.Colors.ink)
                    }
                }

                Section {
                    HStack(spacing: Theme.Spacing.s) {
                        Text(PriceFormatter.shekel)
                            .font(Theme.Typography.priceSmall)
                            .foregroundStyle(Theme.Colors.muted)
                        TextField("0.00", text: $text)
                            .keyboardType(.decimalPad)
                            .font(Theme.Typography.priceSmall)
                            .focused($isFieldFocused)
                            .submitLabel(.done)
                            .onSubmit(saveTyped)
                    }
                    // Prices read "₪12.50" even inside the RTL app.
                    .environment(\.layoutDirection, .leftToRight)
                    .accessibilityElement(children: .combine)
                    .accessibilityLabel("מחיר יעד בשקלים")

                    if let suggestedTarget {
                        Button {
                            text = DecimalCoding.string(suggestedTarget, scale: 2)
                        } label: {
                            Label(
                                "הצעה: " + PriceFormatter.string(suggestedTarget) + " (10% מתחת למחיר הנוכחי)",
                                systemImage: "wand.and.stars"
                            )
                        }
                    }
                } header: {
                    Text("מחיר יעד")
                } footer: {
                    if isValid {
                        Text("כשהמחיר הנמוך ביותר יגיע למחיר היעד או יירד מתחתיו, המוצר יסומן ״מתחת ליעד״ ותופיע תגית בלשונית המועדפים. שדה ריק מבטל את מחיר היעד.")
                    } else {
                        Text("יש להזין מחיר חיובי, למשל 9.90.")
                            .foregroundStyle(Theme.Colors.sale)
                    }
                }

                if favorite.targetPrice != nil {
                    Section {
                        Button("הסרת מחיר היעד", role: .destructive) {
                            save(nil)
                        }
                        .disabled(isSaving)
                    }
                }

                if let errorMessage {
                    Section {
                        Label(errorMessage, systemImage: "exclamationmark.triangle")
                            .foregroundStyle(Theme.Colors.sale)
                    }
                }
            }
            .navigationTitle("מחיר יעד")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("ביטול") { dismiss() }
                        .disabled(isSaving)
                }
                ToolbarItem(placement: .confirmationAction) {
                    if isSaving {
                        ProgressView()
                            .accessibilityLabel("שומר")
                    } else {
                        Button("שמירה", action: saveTyped)
                            .disabled(!isValid)
                    }
                }
            }
            .onAppear { isFieldFocused = true }
        }
        .presentationDetents([.medium, .large])
        .interactiveDismissDisabled(isSaving)
    }

    private func saveTyped() {
        guard isValid else { return }
        save(trimmedText.isEmpty ? nil : parsedTarget)
    }

    private func save(_ target: Decimal?) {
        guard !isSaving else { return }
        isSaving = true
        errorMessage = nil
        Task {
            do {
                try await onSave(target)
                isSaving = false
                dismiss()
            } catch {
                isSaving = false
                errorMessage = error.userMessage
            }
        }
    }
}

import SwiftUI

/// Sheet for adding a product to favorites with a target price, editing that target,
/// or removing the favorite. The in-app alert (badge) fires when the cheapest price in the
/// user's area reaches the target.
struct ProductTargetPriceSheet: View {
    let productName: String
    /// Cheapest current shelf (list) price in the user's area, the base the server's
    /// `below_target` uses (suggestion chip).
    let currentPrice: Decimal?
    /// Lowest shelf price of the last 12 months (suggestion chip).
    let yearlyMinPrice: Decimal?
    let isFavorite: Bool
    /// Returns true when saved; the sheet closes then.
    let onSave: (Decimal?) async -> Bool
    let onRemove: () async -> Bool

    @Environment(\.dismiss) private var dismiss
    @State private var text: String
    @State private var isWorking = false
    @FocusState private var isFieldFocused: Bool

    init(
        productName: String,
        currentPrice: Decimal?,
        yearlyMinPrice: Decimal?,
        initialTarget: Decimal?,
        isFavorite: Bool,
        onSave: @escaping (Decimal?) async -> Bool,
        onRemove: @escaping () async -> Bool
    ) {
        self.productName = productName
        self.currentPrice = currentPrice
        self.yearlyMinPrice = yearlyMinPrice
        self.isFavorite = isFavorite
        self.onSave = onSave
        self.onRemove = onRemove
        _text = State(initialValue: initialTarget.map { DecimalCoding.string($0, scale: 2) } ?? "")
    }

    private var trimmedText: String {
        text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// `.some(nil)` when the field is empty (no target), `nil` when the text is not a valid price.
    private var parsedTarget: Decimal?? {
        guard !trimmedText.isEmpty else { return .some(nil) }
        guard let value = PriceFormatter.parse(trimmedText), value > 0 else { return nil }
        var input = value
        var rounded = Decimal()
        NSDecimalRound(&rounded, &input, 2, .plain)
        return .some(rounded)
    }

    private var isInputValid: Bool {
        parsedTarget != nil
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    HStack(spacing: Theme.Spacing.s) {
                        Text("₪")
                            .font(Theme.Typography.title2)
                            .foregroundStyle(Theme.Colors.muted)
                            .accessibilityHidden(true)
                        TextField("9.90", text: $text)
                            .keyboardType(.decimalPad)
                            .font(Theme.Typography.title2.monospacedDigit())
                            .focused($isFieldFocused)
                            .accessibilityLabel("מחיר יעד בשקלים")
                    }
                    .environment(\.layoutDirection, .leftToRight)
                    .frame(minHeight: Theme.Metrics.minHitTarget)
                } header: {
                    Text("מחיר יעד")
                } footer: {
                    if !isInputValid {
                        Text("הקלידו מחיר תקין, למשל 9.90.")
                            .foregroundStyle(Theme.Colors.sale)
                    } else {
                        Text("כשמחיר המדף הזול ביותר באזור שלכם (בלי מבצעים ומחירי מועדון) יגיע למחיר הזה או פחות, המוצר יסומן במועדפים. אפשר להשאיר ריק ולשמור בלי מחיר יעד.")
                    }
                }

                if !suggestions.isEmpty {
                    Section("הצעות") {
                        ForEach(suggestions) { suggestion in
                            Button {
                                text = DecimalCoding.string(suggestion.price, scale: 2)
                            } label: {
                                HStack {
                                    Text(suggestion.title)
                                        .foregroundStyle(Theme.Colors.ink)
                                    Spacer()
                                    Text(PriceFormatter.string(suggestion.price))
                                        .font(Theme.Typography.bodyEmphasis.monospacedDigit())
                                        .foregroundStyle(Theme.Colors.ink)
                                }
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .accessibilityLabel(suggestion.title + ", " + Theme.priceAccessibilityLabel(suggestion.price))
                        }
                    }
                }

                if isFavorite {
                    Section {
                        Button(role: .destructive) {
                            Task { await remove() }
                        } label: {
                            Label("הסרה מהמועדפים", systemImage: "heart.slash")
                        }
                        .disabled(isWorking)
                    }
                }
            }
            .navigationTitle(isFavorite ? "עריכת מחיר יעד" : "הוספה למועדפים")
            .navigationBarTitleDisplayMode(.inline)
            .safeAreaInset(edge: .top) {
                Text(productName)
                    .font(Theme.Typography.subheadline)
                    .foregroundStyle(Theme.Colors.muted)
                    .lineLimit(2)
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: .infinity)
                    .padding(.horizontal, Theme.Spacing.screen)
                    .padding(.top, Theme.Spacing.s)
            }
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("ביטול") { dismiss() }
                        .disabled(isWorking)
                }
                ToolbarItem(placement: .confirmationAction) {
                    if isWorking {
                        ProgressView()
                            .accessibilityLabel("שומר")
                    } else {
                        Button("שמירה") {
                            Task { await save() }
                        }
                        .fontWeight(.semibold)
                        .disabled(!isInputValid)
                    }
                }
            }
            .interactiveDismissDisabled(isWorking)
        }
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .onAppear { isFieldFocused = true }
    }

    // MARK: - Actions

    private func save() async {
        guard let target = parsedTarget, !isWorking else { return }
        isWorking = true
        let saved = await onSave(target)
        isWorking = false
        if saved { dismiss() }
    }

    private func remove() async {
        guard !isWorking else { return }
        isWorking = true
        let removed = await onRemove()
        isWorking = false
        if removed { dismiss() }
    }

    // MARK: - Suggestions

    private struct Suggestion: Identifiable {
        let id: String
        let title: String
        let price: Decimal
    }

    private var suggestions: [Suggestion] {
        var result: [Suggestion] = []
        if let yearlyMinPrice, yearlyMinPrice > 0 {
            result.append(Suggestion(id: "yearly", title: "מחיר המדף הזול בשנה", price: yearlyMinPrice))
        }
        if let currentPrice, currentPrice > 0 {
            if currentPrice != yearlyMinPrice {
                result.append(Suggestion(id: "current", title: "מחיר המדף הזול היום", price: currentPrice))
            }
            var input = currentPrice * Decimal(9) / Decimal(10)
            var rounded = Decimal()
            NSDecimalRound(&rounded, &input, 1, .down)
            if rounded > 0, rounded != yearlyMinPrice {
                result.append(Suggestion(id: "discount", title: "10% פחות מהיום", price: rounded))
            }
        }
        return result
    }
}

// ButtonStyles.swift — primary / secondary button styles.
//
// PUBLIC API
//   PrimaryButtonStyle(fullWidth: Bool = true)    yellow fill, ink label, min height 50
//   SecondaryButtonStyle(fullWidth: Bool = true)  ink outline, transparent, min height 44
//   Shorthands: .buttonStyle(.themePrimary), .buttonStyle(.themeSecondary),
//               .buttonStyle(.themePrimaryCompact), .buttonStyle(.themeSecondaryCompact)
//   ButtonLabel(title:systemImage:isLoading:)     label with optional SF Symbol and spinner
//
//   Examples:
//     Button("איפה הכי זול?") { findCheapest() }
//         .buttonStyle(.themePrimary)
//
//     Button { Task { await save() } } label: {
//         ButtonLabel(title: "שמירה", systemImage: "checkmark", isLoading: isSaving)
//     }
//     .buttonStyle(.themePrimary)
//     .disabled(isSaving)
//
//     Button("ביטול", role: .cancel) { dismiss() }
//         .buttonStyle(.themeSecondaryCompact)
//
// Both styles read `isEnabled` (dimmed when disabled), shrink slightly while pressed
// (opacity-only under Reduce Motion), and keep at least a 44pt hit target.

import SwiftUI

struct PrimaryButtonStyle: ButtonStyle {
    var fullWidth: Bool = true

    func makeBody(configuration: Configuration) -> some View {
        ThemeButtonBody(configuration: configuration, kind: .primary, fullWidth: fullWidth)
    }
}

struct SecondaryButtonStyle: ButtonStyle {
    var fullWidth: Bool = true

    func makeBody(configuration: Configuration) -> some View {
        ThemeButtonBody(configuration: configuration, kind: .secondary, fullWidth: fullWidth)
    }
}

extension ButtonStyle where Self == PrimaryButtonStyle {
    /// Full-width primary button.
    static var themePrimary: PrimaryButtonStyle { PrimaryButtonStyle(fullWidth: true) }
    /// Primary button sized to its label.
    static var themePrimaryCompact: PrimaryButtonStyle { PrimaryButtonStyle(fullWidth: false) }
}

extension ButtonStyle where Self == SecondaryButtonStyle {
    /// Full-width secondary button.
    static var themeSecondary: SecondaryButtonStyle { SecondaryButtonStyle(fullWidth: true) }
    /// Secondary button sized to its label.
    static var themeSecondaryCompact: SecondaryButtonStyle { SecondaryButtonStyle(fullWidth: false) }
}

/// Button label with an optional leading SF Symbol and a spinner that replaces the
/// icon while `isLoading` is true. The title stays visible so the width does not jump.
struct ButtonLabel: View {
    let title: String
    var systemImage: String? = nil
    var isLoading: Bool = false

    var body: some View {
        HStack(spacing: Theme.Spacing.s) {
            if isLoading {
                ProgressView()
                    .progressViewStyle(.circular)
                    .accessibilityHidden(true)
            } else if let systemImage {
                Image(systemName: systemImage)
                    .accessibilityHidden(true)
            }
            Text(title)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(accessibilityText)
    }

    private var accessibilityText: String {
        isLoading ? title + ", בטעינה" : title
    }
}

// MARK: - Private

private enum ThemeButtonKind {
    case primary
    case secondary
}

private struct ThemeButtonBody: View {
    let configuration: ButtonStyleConfiguration
    let kind: ThemeButtonKind
    let fullWidth: Bool

    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @ScaledMetric(relativeTo: .body) private var horizontalPadding: CGFloat = 20
    @ScaledMetric(relativeTo: .body) private var verticalPadding: CGFloat = 12

    private var isPressed: Bool { configuration.isPressed }
    private var isDestructive: Bool { configuration.role == .destructive }

    private var minHeight: CGFloat {
        kind == .primary ? 50 : Theme.Metrics.minHitTarget
    }

    private var foreground: Color {
        switch kind {
        case .primary:
            return isDestructive ? Theme.Colors.onSale : Theme.Colors.onAccent
        case .secondary:
            return isDestructive ? Theme.Colors.sale : Theme.Colors.ink
        }
    }

    private var fill: Color {
        switch kind {
        case .primary:
            return isDestructive ? Theme.Colors.sale : Theme.Colors.accent
        case .secondary:
            return isPressed ? Theme.Colors.panel : Color.clear
        }
    }

    private var stroke: Color {
        switch kind {
        case .primary:
            return Color.clear
        case .secondary:
            return isDestructive ? Theme.Colors.sale : Theme.Colors.ink
        }
    }

    var body: some View {
        configuration.label
            .font(kind == .primary ? Theme.Typography.headline : Theme.Typography.bodyEmphasis)
            .foregroundStyle(foreground)
            .tint(foreground)
            .multilineTextAlignment(.center)
            .lineLimit(3)
            .padding(.horizontal, horizontalPadding)
            .padding(.vertical, verticalPadding)
            .frame(maxWidth: fullWidth ? .infinity : nil, minHeight: minHeight)
            .background(
                RoundedRectangle(cornerRadius: Theme.Radius.button, style: .continuous)
                    .fill(fill)
            )
            .overlay(
                RoundedRectangle(cornerRadius: Theme.Radius.button, style: .continuous)
                    .strokeBorder(stroke, lineWidth: 1.5)
            )
            .overlay(
                RoundedRectangle(cornerRadius: Theme.Radius.button, style: .continuous)
                    .fill(Color.black.opacity(kind == .primary && isPressed ? 0.08 : 0))
            )
            .contentShape(RoundedRectangle(cornerRadius: Theme.Radius.button, style: .continuous))
            .opacity(isEnabled ? 1 : 0.45)
            .scaleEffect(isPressed && !reduceMotion ? 0.97 : 1)
            .animation(reduceMotion ? nil : .spring(response: 0.25, dampingFraction: 0.8), value: isPressed)
    }
}

// MARK: - Preview

#Preview("Buttons") {
    VStack(spacing: Theme.Spacing.m) {
        Button("איפה הכי זול?") {}
            .buttonStyle(.themePrimary)
        Button {} label: {
            ButtonLabel(title: "מחפשים את הסל הזול", systemImage: "cart", isLoading: true)
        }
        .buttonStyle(.themePrimary)
        Button {} label: {
            ButtonLabel(title: "הוספה לרשימה", systemImage: "plus")
        }
        .buttonStyle(.themeSecondary)
        Button("מחיקת הרשימה", role: .destructive) {}
            .buttonStyle(.themeSecondary)
        HStack(spacing: Theme.Spacing.s) {
            Button("שמירה") {}
                .buttonStyle(.themePrimaryCompact)
            Button("ביטול") {}
                .buttonStyle(.themeSecondaryCompact)
        }
        Button("לא זמין") {}
            .buttonStyle(.themePrimary)
            .disabled(true)
    }
    .padding(Theme.Spacing.screen)
    .themeScreenBackground()
    .themeHebrewPreview()
}

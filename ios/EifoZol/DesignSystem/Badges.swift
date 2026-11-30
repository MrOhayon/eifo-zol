// Badges.swift — small status badges.
//
// PUBLIC API
//   StatusBadge(_ text: String, systemImage: String? = nil, tone: StatusBadge.Tone = .neutral)
//     Tones: .neutral (panel), .tag (shelf yellow), .sale (red, "מבצע"),
//            .club (ink with yellow text, "מחיר מועדון"), .success (green, "מתחת ליעד"),
//            .outline (hairline border only)
//   ClubBadge()                          the standard "מחיר מועדון" badge
//   SaleBadge()                          the standard "מבצע" badge
//   BelowTargetBadge()                   the standard "מתחת למחיר היעד" badge (favorites)
//
//   Examples:
//     StatusBadge("באתר", systemImage: "shippingbox", tone: .outline)
//     if favorite.belowTarget { BelowTargetBadge() }
//
// Badges are not buttons; they carry their text as their VoiceOver label.

import SwiftUI

struct StatusBadge: View {
    enum Tone {
        case neutral
        case tag
        case sale
        case club
        case success
        case outline
    }

    private let text: String
    private let systemImage: String?
    private let tone: Tone

    init(_ text: String, systemImage: String? = nil, tone: Tone = .neutral) {
        self.text = text
        self.systemImage = systemImage
        self.tone = tone
    }

    @ScaledMetric(relativeTo: .caption2) private var horizontalPadding: CGFloat = 6
    @ScaledMetric(relativeTo: .caption2) private var verticalPadding: CGFloat = 2

    private var foreground: Color {
        switch tone {
        case .neutral: return Theme.Colors.ink
        case .tag: return Theme.Colors.tagInk
        case .sale: return Theme.Colors.onSale
        case .club: return Theme.Colors.accent
        case .success: return Theme.Colors.onSuccess
        case .outline: return Theme.Colors.muted
        }
    }

    private var fill: Color {
        switch tone {
        case .neutral: return Theme.Colors.panel
        case .tag: return Theme.Colors.tag
        case .sale: return Theme.Colors.sale
        case .club: return Theme.Colors.clubFill
        case .success: return Theme.Colors.success
        case .outline: return Color.clear
        }
    }

    private var stroke: Color {
        switch tone {
        case .neutral, .outline: return Theme.Colors.rule
        case .tag: return Theme.Colors.tagEdge
        case .sale, .club, .success: return Color.clear
        }
    }

    var body: some View {
        HStack(spacing: Theme.Spacing.xs) {
            if let systemImage {
                Image(systemName: systemImage)
                    .imageScale(.small)
                    .accessibilityHidden(true)
            }
            Text(text)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
        }
        .font(Theme.Typography.badge)
        .foregroundStyle(foreground)
        .padding(.horizontal, horizontalPadding)
        .padding(.vertical, verticalPadding)
        .background(
            RoundedRectangle(cornerRadius: Theme.Radius.tag, style: .continuous)
                .fill(fill)
        )
        .overlay(
            RoundedRectangle(cornerRadius: Theme.Radius.tag, style: .continuous)
                .strokeBorder(stroke, lineWidth: Theme.Metrics.hairline)
        )
        .fixedSize()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(text)
    }
}

struct ClubBadge: View {
    var body: some View {
        StatusBadge("מחיר מועדון", systemImage: "person.crop.circle.badge.checkmark", tone: .club)
    }
}

struct SaleBadge: View {
    var body: some View {
        StatusBadge("מבצע", systemImage: "tag.fill", tone: .sale)
    }
}

struct BelowTargetBadge: View {
    var body: some View {
        StatusBadge("מתחת למחיר היעד", systemImage: "arrow.down", tone: .success)
    }
}

// MARK: - Preview

#Preview("Badges") {
    VStack(alignment: .leading, spacing: Theme.Spacing.s) {
        HStack(spacing: Theme.Spacing.s) {
            ClubBadge()
            SaleBadge()
            BelowTargetBadge()
        }
        HStack(spacing: Theme.Spacing.s) {
            StatusBadge("חדש")
            StatusBadge("2 ב־24", tone: .tag)
            StatusBadge("באתר", systemImage: "shippingbox", tone: .outline)
        }
    }
    .padding(Theme.Spacing.screen)
    .themeScreenBackground()
    .themeHebrewPreview()
}
